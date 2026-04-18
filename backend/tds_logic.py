"""
tds_logic.py — Module 04: TDS/TCS Reconciliation Engine

Reconciles Form 26AS (TRACES) against Books TDS ledger.

Match strategy (3-pass):
  Pass 1: Exact match on TAN + Section + Gross_Amount (±tolerance)
  Pass 2: Section + Gross_Amount match (TAN missing in books)
  Pass 3: Section + TDS_Amount match (gross not available)
"""
from __future__ import annotations
import logging
from typing import Dict, List, Tuple, Optional
import pandas as pd

logger = logging.getLogger(__name__)

# Configurable thresholds
AMOUNT_TOLERANCE_INR = 1.0   # ±₹1 rounding tolerance
TDS_FLAG_THRESHOLD   = 1000  # Flag discrepancies > ₹1,000 as HIGH


def _safe_float(val) -> float:
    try:
        return float(val) if val is not None else 0.0
    except (TypeError, ValueError):
        return 0.0


def _section_norm(s) -> str:
    """Normalise section code: '194C ', '194-C', '194c' → '194C'"""
    import re
    return re.sub(r"[^0-9A-Za-z]", "", str(s or "")).upper()


def _amount_match(a: float, b: float, tol: float = AMOUNT_TOLERANCE_INR) -> bool:
    return abs(a - b) <= tol


def reconcile_tds(
    form_26as_df: pd.DataFrame,
    books_df: pd.DataFrame,
    tolerance: float = AMOUNT_TOLERANCE_INR,
) -> Tuple[pd.DataFrame, Dict]:
    """
    Reconcile Form 26AS entries against Books TDS/TCS ledger.

    Returns
    -------
    results_df : pd.DataFrame
        One row per reconciliation outcome.
    summary    : dict
        Aggregate statistics.
    """
    results: List[Dict] = []

    # Normalise section codes
    if "Section" in form_26as_df.columns:
        form_26as_df = form_26as_df.copy()
        form_26as_df["_section_norm"] = form_26as_df["Section"].apply(_section_norm)
    if "Section" in books_df.columns:
        books_df = books_df.copy()
        books_df["_section_norm"] = books_df["Section"].apply(_section_norm)

    matched_books_idx: set = set()

    # ── Pass 1 + 2 + 3: match each 26AS row ──────────────────────────────────
    for _, row26 in form_26as_df.iterrows():
        tan26      = str(row26.get("TAN", "") or "").strip().upper()
        sec26      = _section_norm(row26.get("Section", ""))
        gross26    = _safe_float(row26.get("Gross_Amount", 0))
        tds26      = _safe_float(row26.get("TDS_Amount", 0))
        ded_date   = row26.get("Deduction_Date")
        deductor   = str(row26.get("Deductor_Name", "") or "")
        booking    = str(row26.get("Booking_Status", "") or "")

        best_match     : Optional[pd.Series] = None
        best_match_idx : Optional[int]       = None
        match_level    : str                 = ""

        unmatched_books = books_df[~books_df.index.isin(matched_books_idx)]

        # Pass 1 — TAN + Section + Gross
        if tan26:
            p1 = unmatched_books[
                (unmatched_books.get("TAN", pd.Series(dtype=str)).str.upper().str.strip() == tan26)
                & (unmatched_books["_section_norm"] == sec26)
            ]
            for idx, brow in p1.iterrows():
                if _amount_match(_safe_float(brow.get("Gross_Amount", 0)), gross26, tolerance):
                    best_match = brow; best_match_idx = idx
                    match_level = "TAN + Section + Amount"
                    break

        # Pass 2 — Section + Gross (TAN missing)
        if best_match is None:
            p2 = unmatched_books[unmatched_books["_section_norm"] == sec26]
            for idx, brow in p2.iterrows():
                if _amount_match(_safe_float(brow.get("Gross_Amount", 0)), gross26, tolerance):
                    best_match = brow; best_match_idx = idx
                    match_level = "Section + Amount"
                    break

        # Pass 3 — Section + TDS amount
        if best_match is None:
            p3 = unmatched_books[unmatched_books["_section_norm"] == sec26]
            for idx, brow in p3.iterrows():
                if _amount_match(_safe_float(brow.get("TDS_Amount", 0)), tds26, tolerance):
                    best_match = brow; best_match_idx = idx
                    match_level = "Section + TDS Amount"
                    break

        if best_match is not None:
            matched_books_idx.add(best_match_idx)
            books_tds    = _safe_float(best_match.get("TDS_Amount", 0))
            books_gross  = _safe_float(best_match.get("Gross_Amount", 0))
            tds_diff     = round(tds26 - books_tds, 2)
            gross_diff   = round(gross26 - books_gross, 2)

            if abs(tds_diff) <= tolerance:
                status = "Fully Matched"
                flag   = ""
            elif abs(tds_diff) > TDS_FLAG_THRESHOLD:
                status = "TDS Mismatch"
                flag   = "HIGH"
            else:
                status = "TDS Mismatch"
                flag   = "MEDIUM"

            results.append({
                "Source":          "26AS + Books",
                "TAN":             tan26,
                "Deductor_Name":   deductor,
                "Section":         row26.get("Section", ""),
                "Deduction_Date":  str(ded_date)[:10] if pd.notna(ded_date) else "",
                "26AS_Gross":      gross26,
                "26AS_TDS":        tds26,
                "Books_Gross":     books_gross,
                "Books_TDS":       books_tds,
                "Gross_Diff":      gross_diff,
                "TDS_Diff":        tds_diff,
                "Books_Party":     str(best_match.get("Party_Name", "") or ""),
                "Books_Date":      str(best_match.get("Date", "") or "")[:10],
                "Books_VoucherNo": str(best_match.get("Voucher_No", "") or ""),
                "Match_Level":     match_level,
                "Status":          status,
                "Flag":            flag,
                "Booking_Status":  booking,
                "Action":          _action(status, tds_diff, booking),
            })
        else:
            # 26AS entry not in Books
            flag = "HIGH" if tds26 > TDS_FLAG_THRESHOLD else "MEDIUM"
            results.append({
                "Source":          "26AS Only",
                "TAN":             tan26,
                "Deductor_Name":   deductor,
                "Section":         row26.get("Section", ""),
                "Deduction_Date":  str(ded_date)[:10] if pd.notna(ded_date) else "",
                "26AS_Gross":      gross26,
                "26AS_TDS":        tds26,
                "Books_Gross":     0.0,
                "Books_TDS":       0.0,
                "Gross_Diff":      gross26,
                "TDS_Diff":        tds26,
                "Books_Party":     "",
                "Books_Date":      "",
                "Books_VoucherNo": "",
                "Match_Level":     "No Match",
                "Status":          "Missing in Books",
                "Flag":            flag,
                "Booking_Status":  booking,
                "Action":          "Post TDS entry in Books; verify with deductor",
            })

    # Books entries not in 26AS
    for idx, brow in books_df.iterrows():
        if idx in matched_books_idx:
            continue
        books_tds = _safe_float(brow.get("TDS_Amount", 0))
        flag = "HIGH" if books_tds > TDS_FLAG_THRESHOLD else "LOW"
        results.append({
            "Source":          "Books Only",
            "TAN":             str(brow.get("TAN", "") or ""),
            "Deductor_Name":   "",
            "Section":         brow.get("Section", ""),
            "Deduction_Date":  "",
            "26AS_Gross":      0.0,
            "26AS_TDS":        0.0,
            "Books_Gross":     _safe_float(brow.get("Gross_Amount", 0)),
            "Books_TDS":       books_tds,
            "Gross_Diff":      -_safe_float(brow.get("Gross_Amount", 0)),
            "TDS_Diff":        -books_tds,
            "Books_Party":     str(brow.get("Party_Name", "") or ""),
            "Books_Date":      str(brow.get("Date", "") or "")[:10],
            "Books_VoucherNo": str(brow.get("Voucher_No", "") or ""),
            "Match_Level":     "No Match",
            "Status":          "Missing in 26AS",
            "Flag":            flag,
            "Booking_Status":  "",
            "Action":          "Check if TDS deposited; verify with TRACES",
        })

    results_df = pd.DataFrame(results)

    # ── Summary ──────────────────────────────────────────────────────────────
    total_26as       = len(form_26as_df)
    total_books      = len(books_df)
    matched          = len([r for r in results if r["Status"] == "Fully Matched"])
    mismatch         = len([r for r in results if r["Status"] == "TDS Mismatch"])
    missing_books    = len([r for r in results if r["Status"] == "Missing in Books"])
    missing_26as     = len([r for r in results if r["Status"] == "Missing in 26AS"])
    high_flags       = len([r for r in results if r.get("Flag") == "HIGH"])

    total_26as_tds   = round(form_26as_df["TDS_Amount"].sum() if "TDS_Amount" in form_26as_df else 0, 2)
    total_books_tds  = round(books_df["TDS_Amount"].sum()     if "TDS_Amount" in books_df     else 0, 2)
    net_tds_diff     = round(total_26as_tds - total_books_tds, 2)

    summary = {
        "total_26as_entries":   total_26as,
        "total_books_entries":  total_books,
        "fully_matched":        matched,
        "tds_mismatch":         mismatch,
        "missing_in_books":     missing_books,
        "missing_in_26as":      missing_26as,
        "high_priority_flags":  high_flags,
        "total_26as_tds":       total_26as_tds,
        "total_books_tds":      total_books_tds,
        "net_tds_diff":         net_tds_diff,
        "match_rate":           round(matched / max(total_26as, 1) * 100, 1),
    }
    logger.info(
        f"TDS recon complete: {matched}/{total_26as} matched, "
        f"diff=Rs.{net_tds_diff}, high_flags={high_flags}"
    )
    return results_df, summary


def _action(status: str, tds_diff: float, booking_status: str) -> str:
    if status == "Fully Matched":
        return "No action required"
    if status == "TDS Mismatch":
        if tds_diff > 0:
            return f"26AS shows Rs.{abs(tds_diff):.2f} more TDS than Books — check if entry missed in Books"
        return f"Books shows Rs.{abs(tds_diff):.2f} more TDS than 26AS — verify deposit with TRACES"
    if status == "Missing in Books":
        return "Post TDS entry in Books matching 26AS; check GSTIN/TAN with deductor"
    if status == "Missing in 26AS":
        b_str = booking_status.upper() if booking_status else ""
        if "U" in b_str or "UNMATCHED" in b_str:
            return "TDS not yet reflected in 26AS — wait for next update or verify challan"
        return "Verify TDS was actually deducted and deposited; check Form 16A"
    return "Review and verify"
