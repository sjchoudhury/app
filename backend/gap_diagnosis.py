"""
gap_diagnosis.py — Deep Gap Diagnosis Engine

This module replicates the manual analysis shown in the conversation:
  1. Itemise every unmatched bank entry (debit or credit)
  2. Detect ERP-side duplicates (same ref/amount/date appearing > once)
  3. Detect ERP entries with no bank counterpart
  4. Compute the arithmetic proof: net gap = sum of all items
  5. Produce a prioritised action list

The output is a structured dict attached to the reconciliation summary
under the key 'gap_diagnosis', and is rendered both in the JSON API
response and in a dedicated Excel sheet by the report generator.

Usage
-----
    from gap_diagnosis import diagnose_gap
    diagnosis = diagnose_gap(results_df, bank_df, erp_df, summary)
    summary['gap_diagnosis'] = diagnosis
"""
from __future__ import annotations

import logging
import re
from typing import Dict, List, Optional
import pandas as pd

logger = logging.getLogger(__name__)

# ── Thresholds ─────────────────────────────────────────────────────────────────
HIGH_PRIORITY_THRESHOLD = 1_000   # flag items ≥ ₹1,000 as HIGH priority
AMOUNT_TOLERANCE        = 1.0     # ₹1 rounding tolerance for arithmetic proof


def diagnose_gap(
    results_df: pd.DataFrame,
    bank_df: pd.DataFrame,
    erp_df: pd.DataFrame,
    summary: Dict,
) -> Dict:
    """
    Run the full gap diagnosis on a completed reconciliation.

    Returns a dict with:
        gap_items         — list of every identified gap item
        erp_duplicates    — ERP entries that appear more than once (same ref/amt/date)
        arithmetic_proof  — step-by-step proof that gap_items add up to the net difference
        priority_actions  — ordered action list (HIGH first)
        net_difference    — the actual net difference this diagnosis explains
        explained         — True if arithmetic proof closes within ±₹1
    """
    if results_df.empty:
        return _empty()

    gap_items       = _collect_gap_items(results_df, bank_df, erp_df)
    erp_dupes       = _detect_erp_duplicates(erp_df, results_df)
    # Merge ERP dupes into gap_items (they are "extra debits in ERP not in bank")
    for d in erp_dupes:
        gap_items.append(d)

    net_diff        = _compute_net_diff(summary, bank_df, erp_df)
    proof           = _build_arithmetic_proof(gap_items, net_diff)
    actions         = _build_action_list(gap_items, erp_dupes, net_diff)

    logger.info(
        f"Gap diagnosis: {len(gap_items)} items, net_diff={net_diff}, "
        f"explained={proof['explained']}, residual={proof['residual']}"
    )
    return {
        "gap_items":        gap_items,
        "erp_duplicates":   erp_dupes,
        "arithmetic_proof": proof,
        "priority_actions": actions,
        "net_difference":   net_diff,
        "explained":        proof["explained"],
        "residual":         proof["residual"],
        "item_count":       len(gap_items),
    }


# ── Step 1: Collect gap items ─────────────────────────────────────────────────

def _collect_gap_items(results_df: pd.DataFrame, bank_df: pd.DataFrame,
                        erp_df: pd.DataFrame) -> List[Dict]:
    """
    Walk results_df and collect every item that contributes to the gap.

    Categories:
        BANK_ONLY_DEBIT    — in bank (debit/payment) but missing from ERP
        BANK_ONLY_CREDIT   — in bank (credit/receipt) but missing from ERP
        ERP_ONLY_DEBIT     — in ERP (debit) but not in bank
        ERP_ONLY_CREDIT    — in ERP (credit) but not in bank
    """
    items: List[Dict] = []

    for _, row in results_df.iterrows():
        status = str(row.get("Status", ""))
        if status not in ("Unmatched in Bank", "Unmatched in ERP"):
            continue
        if status == "ActivMoney Auto-Reconciled":
            continue

        direction = str(row.get("Direction", ""))
        amount    = float(row.get("Bank_Amount", 0) or row.get("ERP_Amount", 0) or 0)
        date_raw  = row.get("Bank_Date") if status == "Unmatched in Bank" else row.get("ERP_Date")
        desc      = (str(row.get("Bank_Description", "") or "").strip()
                     if status == "Unmatched in Bank"
                     else str(row.get("ERP_Description", "") or "").strip())
        ref       = (str(row.get("Bank_Ref", "") or "").strip()
                     if status == "Unmatched in Bank"
                     else str(row.get("ERP_Ref", "") or "").strip())

        try:
            date_str = pd.to_datetime(date_raw).strftime("%d-%b-%Y")
        except Exception:
            date_str = str(date_raw)[:10] if date_raw else ""

        if status == "Unmatched in Bank":
            category  = "BANK_ONLY_DEBIT" if direction == "Dr" else "BANK_ONLY_CREDIT"
            effect    = -amount if direction == "Dr" else +amount   # effect on net (ERP perspective)
            label     = _label(desc, direction)
            source    = "Bank statement"
            action    = _item_action(category, desc, amount)
        else:
            category  = "ERP_ONLY_DEBIT" if direction == "Dr" else "ERP_ONLY_CREDIT"
            effect    = +amount if direction == "Dr" else -amount
            label     = _label(desc, direction)
            source    = "ERP / Books"
            action    = _item_action(category, desc, amount)

        priority = "HIGH" if amount >= HIGH_PRIORITY_THRESHOLD else "MEDIUM" if amount >= 100 else "LOW"

        items.append({
            "category":    category,
            "date":        date_str,
            "description": desc,
            "ref":         ref,
            "amount":      round(amount, 2),
            "direction":   direction,
            "effect":      round(effect, 2),
            "label":       label,
            "source":      source,
            "action":      action,
            "priority":    priority,
        })

    return items


# ── Step 2: Detect ERP duplicates ─────────────────────────────────────────────

def _detect_erp_duplicates(erp_df: pd.DataFrame, results_df: pd.DataFrame) -> List[Dict]:
    """
    Find ERP entries where the same ref+amount+date combination appears more than once.
    These are extra debits/credits in ERP that don't exist in the bank statement.

    Only considers ERP rows that were actually matched — if both copies matched
    bank entries that's fine.  We're looking for cases where one copy matched and
    the duplicate did not, OR neither copy matched.
    """
    if erp_df is None or erp_df.empty:
        return []

    dupes: List[Dict] = []
    df = erp_df.reset_index(drop=True).copy()

    # Get list of ERP descriptions that are in "Unmatched in ERP" results
    unmatched_erp_descs = set()
    if not results_df.empty and "Status" in results_df.columns:
        um = results_df[results_df["Status"] == "Unmatched in ERP"]
        for _, row in um.iterrows():
            d = str(row.get("ERP_Description", "") or "").strip()
            if d:
                unmatched_erp_descs.add(d)

    seen: dict = {}  # (date_norm, amount, ref_clean) → [indices]
    for i, row in df.iterrows():
        amt = float(row.get("deposit", 0) or 0) + float(row.get("withdrawal", 0) or 0)
        if amt == 0:
            continue
        try:
            date_norm = pd.to_datetime(row["date"]).strftime("%Y-%m-%d")
        except Exception:
            continue
        ref = _clean_ref_str(str(row.get("ref_no", "") or ""))
        desc = str(row.get("description", "") or "").strip()

        # Key: date + amount + (ref if available, else normalised desc)
        key = (date_norm, round(amt, 2), ref if ref else _norm_key(desc))
        seen.setdefault(key, []).append((i, row))

    for key, group in seen.items():
        if len(group) <= 1:
            continue

        # Check if at least one of these is in Unmatched ERP (means duplicate caused a gap)
        descs_in_group = [str(r.get("description", "") or "").strip() for _, r in group]
        any_unmatched = any(d in unmatched_erp_descs for d in descs_in_group)
        if not any_unmatched:
            continue

        date_str, amt, key_ref = key
        excess_count = len(group) - 1
        direction    = "Dr" if float(group[0][1].get("withdrawal", 0) or 0) > 0 else "Cr"

        try:
            date_fmt = pd.to_datetime(date_str).strftime("%d-%b-%Y")
        except Exception:
            date_fmt = date_str

        # The effect: duplicate debit in ERP means ERP shows MORE debits than bank
        # → ERP balance is LOWER → gap = +amount per duplicate
        effect   = +amt * excess_count if direction == "Dr" else -amt * excess_count
        priority = "HIGH" if amt >= HIGH_PRIORITY_THRESHOLD else "MEDIUM"

        desc_sample = descs_in_group[0]
        refs_all    = [_clean_ref_str(str(r.get("ref_no", "") or "")) for _, r in group]
        refs_str    = ", ".join(r for r in refs_all if r) or "—"

        dupes.append({
            "category":    "ERP_DUPLICATE_DEBIT" if direction == "Dr" else "ERP_DUPLICATE_CREDIT",
            "date":        date_fmt,
            "description": desc_sample,
            "ref":         refs_str,
            "amount":      round(amt, 2),
            "direction":   direction,
            "effect":      round(effect, 2),
            "excess_count": excess_count,
            "label":       f"Duplicate in ERP: {_label(desc_sample, direction)} (×{len(group)} entries)",
            "source":      "ERP / Books (duplicate entry)",
            "action":      (f"Delete {excess_count} duplicate ERP entry(s) for "
                            f"₹{amt:,.2f} on {date_fmt} — ref {refs_str}. "
                            f"Same ref/amount/date appears {len(group)} times in books."),
            "priority":    priority,
        })

    return dupes


# ── Step 3: Arithmetic proof ───────────────────────────────────────────────────

def _compute_net_diff(summary: Dict, bank_df: pd.DataFrame, erp_df: pd.DataFrame) -> float:
    """
    Net difference = what books show as net inflow MINUS what bank shows as net inflow.
    Positive means books have more net credits than bank.
    Negative means bank has more net debits than books.

    Uses the recon_statement closing balance diff when available (most accurate).
    Falls back to deposit/withdrawal totals.
    """
    rs = summary.get("recon_statement", {})
    if rs:
        l1 = rs.get("level1", {})
        cb = l1.get("closing_balance", {})
        diff = cb.get("diff")
        if diff is not None:
            # recon_statement diff = bank_cb - erp_cb; negate to get "ERP vs bank" perspective
            return round(-float(diff), 2)

    # Fallback: ERP net - bank net
    erp_dep = float(summary.get("erp_total_deposits",    0) or 0)
    erp_wdr = float(summary.get("erp_total_withdrawals", 0) or 0)
    bnk_dep = float(summary.get("bank_total_deposits",   0) or 0)
    bnk_wdr = float(summary.get("bank_total_withdrawals",0) or 0)
    return round((erp_dep - erp_wdr) - (bnk_dep - bnk_wdr), 2)


def _build_arithmetic_proof(gap_items: List[Dict], net_diff: float) -> Dict:
    """
    Verify: sum of all gap item effects == net_diff.

    Groups items by category and shows the running subtotals so a CA can
    follow the logic step by step (exactly like the conversation analysis).
    """
    bank_only_debits  = [i for i in gap_items if i["category"] == "BANK_ONLY_DEBIT"]
    bank_only_credits = [i for i in gap_items if i["category"] == "BANK_ONLY_CREDIT"]
    erp_only_debits   = [i for i in gap_items if i["category"] in ("ERP_ONLY_DEBIT", "ERP_DUPLICATE_DEBIT")]
    erp_only_credits  = [i for i in gap_items if i["category"] in ("ERP_ONLY_CREDIT", "ERP_DUPLICATE_CREDIT")]

    sum_bank_debits   = round(sum(i["amount"] for i in bank_only_debits),  2)
    sum_bank_credits  = round(sum(i["amount"] for i in bank_only_credits), 2)
    sum_erp_debits    = round(sum(i["amount"] * i.get("excess_count", 1) if "excess_count" in i else i["amount"]
                                  for i in erp_only_debits),  2)
    sum_erp_credits   = round(sum(i["amount"] * i.get("excess_count", 1) if "excess_count" in i else i["amount"]
                                  for i in erp_only_credits), 2)

    # Net gap from ERP perspective:
    # extra bank debits make ERP look like it has MORE credits → positive gap
    # extra bank credits make ERP look like it has MORE debits → negative gap
    # extra ERP debits → ERP has more debits → negative gap (ERP net lower)
    # extra ERP credits → ERP has more credits → positive gap (ERP net higher)
    computed = round(
        sum_bank_debits     # bank paid but ERP didn't → ERP net higher by this amount
        - sum_bank_credits  # bank received but ERP didn't → ERP net lower
        - sum_erp_debits    # ERP paid but bank didn't → ERP net lower
        + sum_erp_credits,  # ERP received but bank didn't → ERP net higher
        2,
    )

    residual  = round(net_diff - computed, 2)
    explained = abs(residual) <= AMOUNT_TOLERANCE

    steps = []
    if bank_only_debits:
        steps.append({
            "description": f"Bank debits not in ERP ({len(bank_only_debits)} item(s)) — ERP appears to have extra net credits",
            "items":  [{"date": i["date"], "desc": i["description"][:60], "ref": i["ref"], "amount": i["amount"]} for i in bank_only_debits],
            "subtotal": sum_bank_debits,
            "sign":   "+",
        })
    if bank_only_credits:
        steps.append({
            "description": f"Bank credits not in ERP ({len(bank_only_credits)} item(s)) — ERP appears to have extra net debits",
            "items":  [{"date": i["date"], "desc": i["description"][:60], "ref": i["ref"], "amount": i["amount"]} for i in bank_only_credits],
            "subtotal": sum_bank_credits,
            "sign":   "−",
        })
    if erp_only_debits:
        steps.append({
            "description": f"ERP debits not in bank ({len(erp_only_debits)} item(s)) — ERP has extra payments not executed",
            "items":  [{"date": i["date"], "desc": i["description"][:60], "ref": i["ref"], "amount": i["amount"],
                        "excess": i.get("excess_count", 1)} for i in erp_only_debits],
            "subtotal": sum_erp_debits,
            "sign":   "−",
        })
    if erp_only_credits:
        steps.append({
            "description": f"ERP credits not in bank ({len(erp_only_credits)} item(s)) — ERP has extra receipts not in bank",
            "items":  [{"date": i["date"], "desc": i["description"][:60], "ref": i["ref"], "amount": i["amount"]} for i in erp_only_credits],
            "subtotal": sum_erp_credits,
            "sign":   "+",
        })

    return {
        "steps":              steps,
        "sum_bank_debits":    sum_bank_debits,
        "sum_bank_credits":   sum_bank_credits,
        "sum_erp_debits":     sum_erp_debits,
        "sum_erp_credits":    sum_erp_credits,
        "computed_gap":       computed,
        "actual_gap":         net_diff,
        "residual":           residual,
        "explained":          explained,
        "formula":            (
            f"({sum_bank_debits:,.2f} bank debits not in ERP)"
            f" − ({sum_bank_credits:,.2f} bank credits not in ERP)"
            f" − ({sum_erp_debits:,.2f} ERP debits not in bank)"
            f" + ({sum_erp_credits:,.2f} ERP credits not in bank)"
            f" = ₹{computed:,.2f}"
            + (f" ✓ (matches gap of ₹{net_diff:,.2f})" if explained
               else f" ≠ ₹{net_diff:,.2f} (residual ₹{residual:,.2f} — check for partial matches)")
        ),
    }


# ── Step 4: Priority action list ──────────────────────────────────────────────

def _build_action_list(gap_items: List[Dict], erp_dupes: List[Dict],
                        net_diff: float) -> List[Dict]:
    """
    Produce an ordered action list — HIGH priority first.

    Mirrors the "Action Items" section from the conversation:
      1. HIGH priority missing items (large amounts)
      2. Missing credits / income to post
      3. ERP duplicate removals
      4. LOW priority items
    """
    actions: List[Dict] = []
    order = {"HIGH": 0, "MEDIUM": 1, "LOW": 2}

    for item in sorted(gap_items, key=lambda x: (order.get(x["priority"], 3), -x["amount"])):
        cat = item["category"]
        if "DUPLICATE" in cat:
            verb = "🗑  Delete duplicate"
        elif cat == "BANK_ONLY_DEBIT":
            verb = "📝  Post missing payment"
        elif cat == "BANK_ONLY_CREDIT":
            verb = "📥  Post missing receipt"
        elif cat == "ERP_ONLY_DEBIT":
            verb = "🔍  Verify ERP payment"
        else:
            verb = "🔍  Verify ERP receipt"

        actions.append({
            "priority":    item["priority"],
            "verb":        verb,
            "date":        item["date"],
            "description": item["description"][:80],
            "ref":         item["ref"],
            "amount":      item["amount"],
            "direction":   item["direction"],
            "action":      item["action"],
            "category":    item["category"],
        })

    return actions


# ── Helpers ───────────────────────────────────────────────────────────────────

def _label(desc: str, direction: str) -> str:
    d = desc.upper()
    if "PADDLE" in d:           return "Paddle.net subscription charge"
    if "GOOGLE ADS" in d:       return "Google Ads payment"
    if "FD PREMAT" in d or "FD INTEREST" in d: return "FD premature withdrawal interest income"
    if "FD MATURITY" in d:      return "FD maturity interest income"
    if "SWEEP TRANSFER" in d:   return "Kotak Sweep FD transfer"
    if "ICICI" in d:            return "ICICI credit card payment"
    if "PG BD" in d:            return "Payment gateway charge"
    if "GOOGLE" in d:           return "Google payment"
    if "TWITTER" in d or "DUBLIN" in d: return "Twitter/X Ads payment"
    if "RAZORPAY" in d:         return "RazorPayX payroll transfer"
    if "PHONEPE" in d:          return "PhonePe gateway settlement"
    if "STRIPE" in d:           return "Stripe gateway settlement"
    if "CASHFREE" in d:         return "Cashfree gateway settlement"
    if "UPI" in d:
        return "UPI receipt" if direction == "Cr" else "UPI payment"
    if "NEFT" in d or "RTGS" in d:
        return "Bank transfer receipt" if direction == "Cr" else "Bank transfer payment"
    return desc[:60] if desc else "Unknown transaction"


def _item_action(category: str, desc: str, amount: float) -> str:
    d = desc.upper()
    amt_str = f"₹{amount:,.2f}"

    if category == "BANK_ONLY_DEBIT":
        if "PADDLE" in d:
            return f"Post {amt_str} Paddle.net subscription expense in ERP (Software/Subscriptions a/c)"
        if "GOOGLE ADS" in d:
            return f"Post {amt_str} Google Ads payment in ERP — verify this is not a duplicate of an existing ERP entry"
        if "PG BD" in d or "ICICI" in d:
            return f"Post {amt_str} payment in ERP — identify payee from bank ref and post to correct account"
        return f"Post {amt_str} payment in ERP — not yet recorded in books"

    if category == "BANK_ONLY_CREDIT":
        if "FD" in d and ("PREMAT" in d or "INTEREST" in d or "MATURITY" in d):
            return f"Post {amt_str} FD interest income in ERP (Interest Income a/c) — record each FD separately"
        return f"Post {amt_str} receipt in ERP — income/receipt not yet recorded in books"

    if category in ("ERP_ONLY_DEBIT", "ERP_DUPLICATE_DEBIT"):
        if "GOOGLE ADS" in d:
            return f"Verify: is this {amt_str} Google Ads entry a duplicate? Check if ref number is already posted. Delete if duplicate."
        return f"Verify {amt_str} ERP entry — payment recorded in books but no matching bank debit found. Check if payment was actually made."

    if category in ("ERP_ONLY_CREDIT", "ERP_DUPLICATE_CREDIT"):
        return f"Verify {amt_str} ERP receipt — recorded in books but no matching bank credit found. Check if receipt was received."

    return f"Review {amt_str} entry and reconcile manually"


def _clean_ref_str(ref: str) -> str:
    if not ref or ref.strip() in ("nan", "None", "", "TO"):
        return ""
    r = re.sub(r"[^A-Z0-9]", "", str(ref).upper())
    return r if len(r) >= 6 else ""


def _norm_key(desc: str) -> str:
    """Normalise description for duplicate key (remove noise words)."""
    noise = {"NEFT", "RTGS", "IMPS", "UPI", "IB", "SENT", "PAYMENT",
             "TRANSFER", "TRF", "FROM", "TO", "INDIA", "PVT", "LTD",
             "PRIVATE", "LIMITED", "THE"}
    words = re.findall(r"[A-Z0-9]+", desc.upper())
    return " ".join(w for w in words if w not in noise and len(w) > 2)[:80]


def _empty() -> Dict:
    return {
        "gap_items": [], "erp_duplicates": [], "arithmetic_proof": {},
        "priority_actions": [], "net_difference": 0.0,
        "explained": True, "residual": 0.0, "item_count": 0,
    }
