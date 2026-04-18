"""
tds_loader.py — Module 04: TDS/TCS File Loader

Supports:
  - Form 26AS (PDF or Excel/CSV downloaded from TRACES)
  - Books TDS ledger (Excel/CSV — any standard format)
  - Form 16A / 16B summaries
"""
from __future__ import annotations
import io, logging, re
from typing import Tuple, List, Dict, Optional
import pandas as pd

logger = logging.getLogger(__name__)

# ── Column aliases ─────────────────────────────────────────────────────────────
# Form 26AS column names vary by download format — map them to canonical names
_26AS_ALIASES: dict[str, str] = {
    # Section
    "section": "Section", "section_code": "Section", "tds_section": "Section",
    # Deductor
    "tan_of_deductor": "TAN", "tan": "TAN", "deductor_tan": "TAN",
    "name_of_deductor": "Deductor_Name", "deductor_name": "Deductor_Name",
    "deductor": "Deductor_Name",
    # Date of deduction
    "date_of_deduction": "Deduction_Date", "deduction_date": "Deduction_Date",
    "tds_date": "Deduction_Date",
    # Amounts
    "amount_paid_credited": "Gross_Amount", "amount_paid": "Gross_Amount",
    "gross_amount": "Gross_Amount",
    "tds_deposited": "TDS_Amount", "tds_amount": "TDS_Amount",
    "tax_deducted": "TDS_Amount", "tax_deposited": "TDS_Amount",
    # Status
    "status_of_booking": "Booking_Status", "booking_status": "Booking_Status",
    # Transaction date / challan
    "date_of_deposit": "Deposit_Date", "deposit_date": "Deposit_Date",
    "challan_serial_no": "Challan_No", "challan_no": "Challan_No",
}

_BOOKS_ALIASES: dict[str, str] = {
    # Date
    "date": "Date", "voucher_date": "Date", "txn_date": "Date",
    "transaction_date": "Date", "deduction_date": "Date",
    # Party / vendor
    "party_name": "Party_Name", "vendor_name": "Party_Name",
    "deductee": "Party_Name", "name": "Party_Name",
    # Section
    "section": "Section", "tds_section": "Section", "nature_of_payment": "Section",
    # TAN
    "tan": "TAN", "deductor_tan": "TAN",
    # Amounts
    "gross_amount": "Gross_Amount", "taxable_amount": "Gross_Amount",
    "amount_paid": "Gross_Amount", "payment_amount": "Gross_Amount",
    "tds_amount": "TDS_Amount", "tds": "TDS_Amount",
    "tax_deducted": "TDS_Amount", "tds_deducted": "TDS_Amount",
    # TCS
    "tcs_amount": "TCS_Amount", "tcs": "TCS_Amount",
    # Reference
    "voucher_no": "Voucher_No", "ref_no": "Voucher_No",
}


def _normalise_col(col: str) -> str:
    return re.sub(r"[^a-z0-9]", "_", col.strip().lower()).strip("_")


def _rename_cols(df: pd.DataFrame, alias_map: dict) -> pd.DataFrame:
    rename = {}
    for col in df.columns:
        norm = _normalise_col(col)
        if norm in alias_map:
            rename[col] = alias_map[norm]
    return df.rename(columns=rename)


def _to_numeric(df: pd.DataFrame, cols: list[str]) -> pd.DataFrame:
    for col in cols:
        if col in df.columns:
            df[col] = (
                df[col].astype(str)
                .str.replace(",", "", regex=False)
                .str.replace("(", "-", regex=False)
                .str.replace(")", "", regex=False)
                .str.strip()
            )
            df[col] = pd.to_numeric(df[col], errors="coerce").fillna(0.0)
    return df


def _to_date(df: pd.DataFrame, cols: list[str]) -> pd.DataFrame:
    for col in cols:
        if col in df.columns:
            df[col] = pd.to_datetime(df[col], dayfirst=True, errors="coerce")
    return df


# ── Form 26AS Loader ─────────────────────────────────────────────────────────

def load_26as_from_bytes(
    file_bytes: bytes,
    filename: str,
) -> Tuple[pd.DataFrame, List[str]]:
    """
    Load Form 26AS data (Excel or CSV from TRACES).

    Returns (df, messages).
    df columns: TAN, Deductor_Name, Section, Deduction_Date,
                Gross_Amount, TDS_Amount, Booking_Status, Challan_No, Deposit_Date
    """
    messages: List[str] = []
    ext = filename.rsplit(".", 1)[-1].lower() if "." in filename else ""

    try:
        if ext in ("xls", "xlsx"):
            raw = pd.read_excel(io.BytesIO(file_bytes), dtype=str)
        elif ext == "csv":
            raw = pd.read_csv(io.BytesIO(file_bytes), dtype=str, encoding="utf-8-sig",
                              skip_blank_lines=True)
        else:
            # Try CSV first, then Excel
            try:
                raw = pd.read_csv(io.BytesIO(file_bytes), dtype=str, encoding="utf-8-sig")
            except Exception:
                raw = pd.read_excel(io.BytesIO(file_bytes), dtype=str)
    except Exception as exc:
        return pd.DataFrame(), [f"Could not read Form 26AS file: {exc}"]

    raw.columns = [str(c).strip() for c in raw.columns]
    df = _rename_cols(raw, _26AS_ALIASES)

    # Drop rows with no TDS_Amount
    if "TDS_Amount" in df.columns:
        df = _to_numeric(df, ["TDS_Amount", "Gross_Amount"])
        df = df[df["TDS_Amount"].abs() > 0].copy()
    else:
        messages.append("Warning: TDS_Amount column not found — check column headers")

    # Ensure required columns exist
    for col in ["TAN", "Deductor_Name", "Section", "TDS_Amount", "Gross_Amount"]:
        if col not in df.columns:
            df[col] = ""
            messages.append(f"Column '{col}' not found — defaulting to blank")

    df = _to_date(df, ["Deduction_Date", "Deposit_Date"])
    df = _to_numeric(df, ["TDS_Amount", "Gross_Amount"])
    df = df.reset_index(drop=True)

    messages.append(f"Form 26AS: {len(df)} TDS entries loaded from {filename}")
    return df, messages


# ── Books TDS Ledger Loader ──────────────────────────────────────────────────

def load_tds_books_from_bytes(
    file_bytes: bytes,
    filename: str,
) -> Tuple[pd.DataFrame, List[str]]:
    """
    Load TDS ledger from Books/ERP (Excel or CSV).

    Returns (df, messages).
    df columns: Date, Party_Name, Section, TAN, Gross_Amount,
                TDS_Amount, TCS_Amount, Voucher_No
    """
    messages: List[str] = []
    ext = filename.rsplit(".", 1)[-1].lower() if "." in filename else ""

    try:
        if ext in ("xls", "xlsx"):
            raw = pd.read_excel(io.BytesIO(file_bytes), dtype=str)
        else:
            raw = pd.read_csv(io.BytesIO(file_bytes), dtype=str, encoding="utf-8-sig",
                              skip_blank_lines=True)
    except Exception as exc:
        return pd.DataFrame(), [f"Could not read Books TDS file: {exc}"]

    raw.columns = [str(c).strip() for c in raw.columns]
    df = _rename_cols(raw, _BOOKS_ALIASES)

    for col in ["Date", "Party_Name", "Section", "TDS_Amount", "Gross_Amount", "TCS_Amount"]:
        if col not in df.columns:
            df[col] = "" if col not in ("TDS_Amount", "Gross_Amount", "TCS_Amount") else 0.0
            if col in ("TDS_Amount", "Gross_Amount"):
                messages.append(f"Column '{col}' not found in Books TDS file")

    df = _to_date(df, ["Date"])
    df = _to_numeric(df, ["TDS_Amount", "Gross_Amount", "TCS_Amount"])

    # Drop zero rows
    df = df[df["TDS_Amount"].abs() + df["TCS_Amount"].abs() > 0].copy()
    df = df.reset_index(drop=True)

    messages.append(f"Books TDS/TCS: {len(df)} entries loaded from {filename}")
    return df, messages
