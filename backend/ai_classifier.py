# -*- coding: utf-8 -*-
"""
ai_classifier.py -- AI-powered features for FinRecon Bank Reconciliation.

Four capabilities:
  1. classify_unmatched_transactions() -- suggests Zoho Books account heads.
  2. generate_cfr_narrative() -- CFO-ready executive summary paragraph.
  3. explain_differences() -- rule-based + AI explanation of review/unmatched rows.
  4. generate_journal_entries() -- converts classifications to double-entry JVs.
"""

import json
import logging
import os
import uuid
from typing import Dict, List

logger = logging.getLogger(__name__)

# Emergent LLM key supports Claude/GPT/Gemini
EMERGENT_LLM_KEY = os.environ.get("EMERGENT_LLM_KEY", "")
MODEL_PROVIDER   = "anthropic"
MODEL            = "claude-sonnet-4-20250514"

CATEGORIES = [
    "Customer Receipt",
    "Vendor Payment",
    "Gateway Settlement",
    "Salary / Payroll",
    "GST / Tax Payment",
    "Bank Charges",
    "Investment / FD",
    "Own Account Transfer",
    "Loan / EMI",
    "Refund Received",
    "Expense",
    "Unknown",
]

# JV templates: category -> (debit_account, credit_account)
# {account_head} is substituted with the AI-suggested account head at runtime.
_JV_TEMPLATES = {
    "Customer Receipt":     ("Bank A/c",              "{account_head}"),
    "Gateway Settlement":   ("Bank A/c",              "{account_head}"),
    "Refund Received":      ("Bank A/c",              "{account_head}"),
    "Vendor Payment":       ("{account_head}",         "Bank A/c"),
    "GST / Tax Payment":    ("GST / Tax Payable A/c", "Bank A/c"),
    "Salary / Payroll":     ("Employee Costs A/c",    "Bank A/c"),
    "Bank Charges":         ("Bank Charges A/c",      "Bank A/c"),
    "Investment / FD":      ("{account_head}",         "Bank A/c"),
    "Own Account Transfer": ("{account_head}",         "Bank A/c"),
    "Loan / EMI":           ("Loan / EMI Payable A/c","Bank A/c"),
    "Expense":              ("{account_head}",         "Bank A/c"),
    "Unknown":              ("{account_head}",         "Bank A/c"),
}

# Rule-based explanation patterns -- checked before calling Claude.
# Tuple: (condition_fn, reason, risk_level, suggested_action)
_RULE_PATTERNS = [
    (
        lambda r: abs(float(r.get("amount_diff", 0))) < 1.0
                  and float(r.get("confidence", 100)) < 75,
        "Description mismatch only -- amounts match but narrations differ",
        "LOW",
        "Verify this is the same transaction. If confirmed, accept the match.",
    ),
    (
        lambda r: any(kw in str(r.get("bank_desc", "")).lower()
                      for kw in ["chrg", "charge", "fee", "service tax",
                                 "gst on", "maintenance"]),
        "Bank service charge -- not posted in ERP books",
        "MEDIUM",
        "Post as: Dr Bank Charges A/c -> Cr Bank A/c in Zoho Books.",
    ),
    (
        lambda r: any(kw in str(r.get("bank_desc", "")).lower()
                      for kw in ["neft", "rtgs", "imps", "upi", "transfer"])
                  and float(r.get("amount_diff", 0)) == 0,
        "Fund transfer -- ERP posting date may differ from bank value date",
        "LOW",
        "Check if the ERP entry is on a different date. Adjust if needed.",
    ),
    (
        lambda r: any(kw in str(r.get("bank_desc", "")).lower()
                      for kw in ["emi", "loan", "repay", "installment"]),
        "Loan EMI/repayment -- verify principal vs interest split in books",
        "MEDIUM",
        "Split: Dr Loan A/c (principal) + Dr Interest A/c -> Cr Bank A/c.",
    ),
    (
        lambda r: any(kw in str(r.get("bank_desc", "")).lower()
                      for kw in ["tds", "tax deducted", "advance tax",
                                 "etax", "income tax"]),
        "Tax payment (TDS/advance tax) -- verify challan reference",
        "MEDIUM",
        "Post: Dr TDS/Advance Tax A/c -> Cr Bank A/c. Attach challan.",
    ),
    (
        lambda r: any(kw in str(r.get("bank_desc", "")).lower()
                      for kw in ["salary", "payroll", "razorpayx", "wages"]),
        "Salary/payroll disbursement -- ERP posting may be pending",
        "MEDIUM",
        "Post payroll JV: Dr Employee Costs -> Cr Bank A/c.",
    ),
    (
        lambda r: any(kw in str(r.get("bank_desc", "")).lower()
                      for kw in ["interest", "int cr", "int earned",
                                 "savings int"])
                  and str(r.get("direction", "")).upper() == "CR",
        "Bank interest credited -- record as Other Income",
        "LOW",
        "Post: Dr Bank A/c -> Cr Bank Interest Income A/c.",
    ),
    (
        lambda r: 0 < abs(float(r.get("amount_diff", 0))) < 500
                  and float(r.get("confidence", 100)) >= 60,
        "Small amount difference -- likely bank charge, rounding, or TDS",
        "LOW",
        "Check for bank charges or TDS. Post the difference separately.",
    ),
    (
        lambda r: abs(float(r.get("amount_diff", 0))) > 0
                  and "date" in str(r.get("match_method", "")).lower(),
        "Amount and date mismatch -- may be part-payment or different period",
        "HIGH",
        "Verify with vendor/customer. May need to split into multiple entries.",
    ),
]


# =============================================================================
# Public API
# =============================================================================

async def classify_unmatched_transactions(
    unmatched_rows: List[Dict],
    company: str = "",
) -> List[Dict]:
    """
    Classify unmatched bank transactions using Claude.

    Args:
        unmatched_rows: list of dicts with keys:
            id, date, direction ('Cr'/'Dr'), amount, description, ref_no
        company: company name for context (optional)

    Returns:
        [{id, category, account_head, confidence, note}]
        Empty list on API failure (non-fatal).
    """
    if not unmatched_rows:
        return []

    lines = []
    for row in unmatched_rows:
        amt  = abs(float(row.get("amount", 0)))
        dirn = "CREDIT (money IN)" if row.get("direction") == "Cr" \
               else "DEBIT (money OUT)"
        date = str(row.get("date", ""))[:10]
        desc = str(row.get("description", ""))[:100].strip()
        lines.append(f"{row['id']}. [{date}] {dirn}  Rs{amt:,.2f}  |  {desc}")

    cat_list = "\n".join(f"  - {c}" for c in CATEGORIES)
    ctx      = f"Company context: {company}. " if company else ""

    prompt = (
        f"{ctx}You are a CA (Chartered Accountant) classifying Indian bank "
        f"transactions for Zoho Books.\n\n"
        f"For each transaction, choose ONE category from:\n{cat_list}\n\n"
        f"Also suggest the specific Zoho Books account head "
        f"(e.g. 'Sales - Domestic', 'Office Expenses', 'Kotak Current A/c').\n\n"
        f"Transactions:\n{chr(10).join(lines)}\n\n"
        f"Reply ONLY with valid JSON, no markdown:\n"
        f'[{{"id":1,"category":"Customer Receipt",'
        f'"account_head":"Sales - Domestic","confidence":"High","note":"..."}}]'
    )

    try:
        text = await _call_claude(prompt, max_tokens=2000)
        text = text.strip()
        if text.startswith("```"):
            parts = text.split("```")
            text  = parts[1].lstrip("json").strip() if len(parts) > 1 else text
        parsed = json.loads(text)
        logger.info(f"AI classified {len(parsed)} transactions")
        return parsed
    except Exception as exc:
        logger.warning(f"AI classification failed (non-fatal): {exc}")
        return []


async def explain_differences(
    rows: List[Dict],
    company: str = "",
) -> List[Dict]:
    """
    Explain WHY reconciliation rows have issues.

    Each row should have: id, date, direction, amount, bank_desc, erp_desc,
    amount_diff, match_method, confidence, status

    Returns:
        [{id, reason, risk_level, suggested_action, source}]
        source: 'rule' | 'ai' | 'fallback'
    """
    if not rows:
        return []

    results:  List[Dict] = []
    needs_ai: List[Dict] = []

    for row in rows:
        matched = False
        for condition, reason, risk, action in _RULE_PATTERNS:
            try:
                if condition(row):
                    results.append({
                        "id":               row.get("id"),
                        "reason":           reason,
                        "risk_level":       risk,
                        "suggested_action": action,
                        "source":           "rule",
                    })
                    matched = True
                    break
            except Exception:
                continue
        if not matched:
            needs_ai.append(row)

    if needs_ai:
        try:
            lines = []
            for r in needs_ai:
                diff = float(r.get("amount_diff", 0))
                lines.append(
                    f"{r['id']}. [{str(r.get('date',''))[:10]}] "
                    f"{r.get('direction','?')}  "
                    f"Rs{abs(float(r.get('amount',0))):,.2f}  "
                    f"Bank:\"{str(r.get('bank_desc',''))[:80]}\"  "
                    f"ERP:\"{str(r.get('erp_desc',''))[:80]}\"  "
                    f"Diff:Rs{diff:+.2f}  "
                    f"Status:{r.get('status','?')}  "
                    f"Conf:{r.get('confidence','?')}%"
                )
            ctx = f"Company: {company}. " if company else ""
            prompt = (
                f"{ctx}You are an Indian CA reviewing bank reconciliation "
                f"exceptions. For each row, explain the most likely reason "
                f"(max 12 words), classify risk as HIGH/MEDIUM/LOW, and give "
                f"a specific action (max 15 words).\n\n"
                f"Rows:\n{chr(10).join(lines)}\n\n"
                f"Reply ONLY with valid JSON, no markdown:\n"
                f'[{{"id":1,"reason":"...","risk_level":"MEDIUM",'
                f'"suggested_action":"..."}}]'
            )
            text = await _call_claude(prompt, max_tokens=1500)
            text = text.strip()
            if text.startswith("```"):
                parts = text.split("```")
                text  = parts[1].lstrip("json").strip() if len(parts) > 1 else text
            for item in json.loads(text):
                item["source"] = "ai"
                results.append(item)
        except Exception as exc:
            logger.warning(f"AI difference explanation failed (non-fatal): {exc}")
            for r in needs_ai:
                results.append({
                    "id":               r.get("id"),
                    "reason":           "Mismatch -- requires manual review",
                    "risk_level":       "MEDIUM",
                    "suggested_action": "Verify transaction with bank and ERP.",
                    "source":           "fallback",
                })

    return results


def generate_journal_entries(
    classified_rows: List[Dict],
    bank_account: str = "Bank A/c",
) -> List[Dict]:
    """
    Convert AI-classified unmatched transactions into suggested journal entries.

    Args:
        classified_rows: output of classify_unmatched_transactions() merged
            with original row data (id, date, direction, amount,
            description, category, account_head, confidence)
        bank_account: name of the bank ledger in Zoho Books

    Returns:
        [{id, date, narration, debit_account, credit_account,
          amount, ref, category, confidence, ready_to_post}]
    """
    if not classified_rows:
        return []

    entries = []
    for row in classified_rows:
        category     = row.get("category", "Unknown")
        account_head = row.get("account_head") or "Suspense A/c"
        amount       = abs(float(row.get("amount", 0)))
        confidence   = row.get("confidence", "Low")

        tpl     = _JV_TEMPLATES.get(category, _JV_TEMPLATES["Unknown"])
        dr_acct = tpl[0].replace("{account_head}", account_head) \
                        .replace("Bank A/c", bank_account)
        cr_acct = tpl[1].replace("{account_head}", account_head) \
                        .replace("Bank A/c", bank_account)

        entries.append({
            "id":             row.get("id"),
            "date":           str(row.get("date", ""))[:10],
            "narration":      f"{str(row.get('description',''))[:60]} [{category}]".strip(),
            "debit_account":  dr_acct,
            "credit_account": cr_acct,
            "amount":         round(amount, 2),
            "ref":            str(row.get("ref_no", "") or ""),
            "category":       category,
            "confidence":     confidence,
            "ready_to_post":  (category != "Unknown" and confidence == "High"),
        })

    ready = sum(1 for e in entries if e["ready_to_post"])
    logger.info(f"Generated {len(entries)} JV entries ({ready} ready to post)")
    return entries


async def generate_cfr_narrative(summary: Dict) -> str:
    """Generate a 3-5 sentence CFO-ready executive summary paragraph."""
    company = summary.get("company", "The company")
    p_from  = summary.get("period_from", "")
    p_to    = summary.get("period_to",   "")
    period  = f"{p_from} to {p_to}" if p_from and p_to \
              else summary.get("period", "the period")

    ub      = summary.get("unmatched_bank", 0)
    ue      = summary.get("unmatched_erp",  0)
    rate    = summary.get("match_rate",     0)
    dep     = summary.get("bank_total_deposits",    0)
    wdr     = summary.get("bank_total_withdrawals", 0)
    ob      = summary.get("opening_balance", 0)
    cb      = summary.get("closing_balance", 0)
    dups    = summary.get("duplicates", [])
    dup_cnt = len(dups)
    dup_amt = sum(d.get("amount", 0) for d in dups)

    def inr(v):
        try:
            v = float(v)
            if v >= 1_00_00_000: return f"Rs{v/1_00_00_000:.2f} Cr"
            if v >= 1_00_000:    return f"Rs{v/1_00_000:.2f} L"
            return f"Rs{v:,.2f}"
        except Exception:
            return str(v)

    dup_note = (
        f"CRITICAL: {dup_cnt} potential duplicate(s) totalling {inr(dup_amt)} detected."
        if dup_cnt > 0 else "No duplicate payments detected."
    )

    prompt = (
        f"Write a concise 3-5 sentence bank reconciliation executive summary "
        f"for the CFO.\n\n"
        f"Company: {company} | Period: {period}\n"
        f"Opening: {inr(ob)} | Closing: {inr(cb)}\n"
        f"Match rate: {rate}% | Unmatched Bank: {ub} | Unmatched ERP: {ue}\n"
        f"Total deposits: {inr(dep)} | Total withdrawals: {inr(wdr)}\n"
        f"Duplicates: {dup_note}\n\n"
        f"Instructions: professional tone, Indian number notation, no bullet "
        f"points, 3-5 sentences maximum."
    )

    try:
        text = await _call_claude(prompt, max_tokens=350)
        return text.strip()
    except Exception as exc:
        logger.warning(f"CFO narrative failed (non-fatal): {exc}")
        return ""


# =============================================================================
# Internal helper
# =============================================================================

async def _call_claude(prompt: str, max_tokens: int = 1000) -> str:
    """Call Claude via Emergent LLM key (non-fatal on failure)."""
    if not EMERGENT_LLM_KEY:
        logger.warning("EMERGENT_LLM_KEY not set; skipping AI call")
        return ""
    try:
        from emergentintegrations.llm.chat import LlmChat, UserMessage
        chat = (
            LlmChat(
                api_key=EMERGENT_LLM_KEY,
                session_id=f"finrecon-{uuid.uuid4().hex[:8]}",
                system_message="You are a senior Indian Chartered Accountant. Reply precisely and ONLY in the format requested.",
            )
            .with_model(MODEL_PROVIDER, MODEL)
            .with_max_tokens(max_tokens)
        )
        reply = await chat.send_message(UserMessage(text=prompt))
        return (reply or "").strip()
    except Exception as exc:
        logger.warning(f"LLM call failed (non-fatal): {exc}")
        return ""
