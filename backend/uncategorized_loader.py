"""
Uncategorized Transaction Loader
---------------------------------
Loads a multi-bank uncategorized transaction export (e.g. KoinX, custom Excel)
and filters rows that belong to a specific bank account.

Format detected (KoinX style):
  Date | Incoming Asset | Outgoing Asset | From | To | Amount In |
  Deposit | Withdraw | Description | Category | Account Head

Matching strategy:
  - Extract the last 4 digits of the bank account number
  - Filter rows where 'From' or 'To' column contains that suffix
  - Works for names like "Kotak Bank - 6672", "SBI A/c 6672", etc.
"""

import re
import io
import logging
import pandas as pd
from pathlib import Path
from typing import Tuple, List, Optional, Dict

logger = logging.getLogger(__name__)


def load_uncategorized_from_bytes(
    file_bytes: bytes,
    filename: str,
    account_number: str = '',
    bank_filename: str = '',
) -> Tuple[pd.DataFrame, List[str], Dict]:
    """
    Load and filter uncategorized transactions.

    Args:
        file_bytes:     Raw bytes of the Excel/CSV file.
        filename:       Name of the uploaded file (for format detection).
        account_number: Full or partial account number to filter by.
                        If empty, tries to extract from bank_filename.
        bank_filename:  Filename of the bank statement (fallback for acct detection).

    Returns:
        (filtered_df, messages, meta)
        meta = {'account_suffix': str, 'total_rows': int, 'matched_rows': int, 'bank_label': str}
    """
    messages = []
    meta = {'account_suffix': '', 'total_rows': 0, 'matched_rows': 0, 'bank_label': ''}

    # ── Detect account suffix ──────────────────────────────────────────────
    suffix = _extract_account_suffix(account_number or bank_filename)
    if not suffix:
        messages.append("No account number found — returning all uncategorized rows unfiltered.")
    else:
        meta['account_suffix'] = suffix
        messages.append(f"Filtering uncategorized transactions for account suffix ···{suffix}")

    # ── Load file ──────────────────────────────────────────────────────────
    ext = Path(filename).suffix.lower()
    try:
        if ext in ('.xlsx', '.xls'):
            df_raw = pd.read_excel(io.BytesIO(file_bytes), header=0)
        elif ext == '.csv':
            df_raw = pd.read_csv(io.BytesIO(file_bytes), encoding='utf-8-sig')
        else:
            messages.append(f"Unsupported format: {ext}")
            return pd.DataFrame(), messages, meta
    except Exception as e:
        messages.append(f"Failed to read uncategorized file: {e}")
        return pd.DataFrame(), messages, meta

    meta['total_rows'] = len(df_raw)
    messages.append(f"Loaded {len(df_raw)} total uncategorized rows")

    # ── Normalise column names ─────────────────────────────────────────────
    df_raw.columns = [str(c).strip() for c in df_raw.columns]

    # Drop any completely empty rows
    df_raw = df_raw.dropna(how='all').reset_index(drop=True)

    # ── Filter by account suffix ───────────────────────────────────────────
    if suffix:
        mask = _build_account_mask(df_raw, suffix)
        df_filtered = df_raw[mask].copy()
        bank_label = _detect_bank_label(df_raw, suffix)
        meta['bank_label'] = bank_label
        meta['matched_rows'] = len(df_filtered)
        messages.append(
            f"Filtered to {len(df_filtered)} rows matching '{bank_label or suffix}'"
        )
        if df_filtered.empty:
            messages.append(
                f"No rows matched account suffix '{suffix}'. "
                f"Available accounts: {_list_accounts(df_raw)}"
            )
    else:
        df_filtered = df_raw.copy()
        meta['matched_rows'] = len(df_filtered)

    # ── Standardise output ─────────────────────────────────────────────────
    df_out = _normalise(df_filtered)
    return df_out, messages, meta


# ── Helpers ────────────────────────────────────────────────────────────────

def _extract_account_suffix(text: str) -> str:
    """Extract the last 4 digits of an account number from a string."""
    if not text:
        return ''
    # Match patterns like: 5412166672, 6672, Kotak-6672, etc.
    # Prefer a longer digit sequence (account number in filename)
    m = re.search(r'(\d{8,})', text)
    if m:
        return m.group(1)[-4:]
    m = re.search(r'(\d{4,})', text)
    if m:
        return m.group(1)[-4:]
    return ''


def _build_account_mask(df: pd.DataFrame, suffix: str) -> pd.Series:
    """Return boolean mask for rows where any account-related column contains the account suffix."""
    mask = pd.Series(False, index=df.index)
    # Standard columns + KoinX-specific columns ('Custom Name for Source', 'Transaction Source')
    candidate_cols = [
        'From', 'To', 'from', 'to', 'Account', 'Bank', 'account',
        'Custom Name for Source', 'Transaction Source',
        'custom name for source', 'transaction source',
    ]
    for col in candidate_cols:
        if col in df.columns:
            col_str = df[col].fillna('').astype(str)
            mask = mask | col_str.str.contains(suffix, case=False, na=False)
    return mask


def _detect_bank_label(df: pd.DataFrame, suffix: str) -> str:
    """Find the human-readable bank label for this suffix."""
    for col in ['From', 'To', 'Account', 'Bank']:
        if col not in df.columns:
            continue
        matches = df[col].dropna().astype(str)
        matches = matches[matches.str.contains(suffix, case=False, na=False)]
        if not matches.empty:
            # Return the most common label
            return matches.mode().iloc[0]
    return suffix


def _list_accounts(df: pd.DataFrame) -> str:
    """Return a string listing all unique account names in From/To columns."""
    accounts = set()
    for col in ['From', 'To']:
        if col in df.columns:
            vals = df[col].dropna().astype(str).unique()
            accounts.update(v for v in vals if v and v != '-' and len(v) > 2)
    return ', '.join(sorted(accounts)[:10]) or 'none found'


def _normalise(df: pd.DataFrame) -> pd.DataFrame:
    """Standardise the uncategorized df to a consistent schema.

    Output always contains: date, deposit, withdrawal, description, ref_no, source
    These match the columns that bank_reconciliation_logic expects.
    """
    df = df.copy()

    # ── KoinX format detection ─────────────────────────────────────────────
    # KoinX CSVs have 'Date and Time (UTC)', 'Type', 'Recieved Coin Amount',
    # 'Sent Coin Amount', 'Transaction Hash' columns.
    is_koinx = 'Date and Time (UTC)' in df.columns and 'Transaction Hash' in df.columns

    if is_koinx:
        def _f(v):
            try: return abs(float(str(v).replace(',', '').strip() or 0))
            except: return 0.0

        records = []
        for _, row in df.iterrows():
            date = pd.to_datetime(row.get('Date and Time (UTC)'), errors='coerce')
            typ  = str(row.get('Type', '')).strip().lower()   # 'deposit' or 'withdrawal'
            recv = _f(row.get('Recieved Coin Amount', 0))
            sent = _f(row.get('Sent Coin Amount', 0))
            # KoinX Deposit = money IN to account = bank deposit (Cr)
            # KoinX Withdrawal = money OUT of account = bank withdrawal (Dr)
            deposit    = recv if typ == 'deposit'    else 0.0
            withdrawal = sent if typ == 'withdrawal' else 0.0
            # Description: prefer 'Description' col, fallback to 'Label'
            desc = str(row.get('Description') or row.get('Label') or '').strip()
            if desc in ('-', '', 'nan'):
                desc = str(row.get('Label') or '').strip()
            # Ref: Transaction Hash is the UPI ref in KoinX
            ref = str(row.get('Transaction Hash') or '').strip()
            if ref in ('-', '', 'nan'):
                ref = ''
            records.append({
                'date':        date,
                'deposit':     deposit,
                'withdrawal':  withdrawal,
                'description': desc,
                'ref_no':      ref,
                'source':      'uncategorized',
            })
        return pd.DataFrame(records).reset_index(drop=True)

    # ── Generic / legacy format ────────────────────────────────────────────
    date_col = next((c for c in df.columns if 'date' in c.lower()), None)
    if date_col:
        df['date'] = pd.to_datetime(
            df[date_col].astype(str).str.split('•').str[0].str.strip(),
            format='%b %d, %Y', errors='coerce'
        )

    for col in ['Deposit', 'Withdraw', 'Amount In', 'Amount Out']:
        if col in df.columns:
            df[col] = pd.to_numeric(
                df[col].astype(str).str.replace(',', '').str.strip().replace('-', '0'),
                errors='coerce'
            ).fillna(0.0)

    if 'Deposit' not in df.columns and 'Amount In' in df.columns:
        df['Deposit'] = df['Amount In']
    if 'Withdraw' not in df.columns and 'Amount Out' in df.columns:
        df['Withdraw'] = df['Amount Out']

    # Map to standard column names
    if 'deposit' not in df.columns:
        df['deposit']    = df.get('Deposit', pd.Series(0.0, index=df.index)).fillna(0.0)
    if 'withdrawal' not in df.columns:
        df['withdrawal'] = df.get('Withdraw', pd.Series(0.0, index=df.index)).fillna(0.0)

    desc_col = next((c for c in df.columns if any(k in c.lower()
                     for k in ['desc', 'narr', 'detail', 'particular'])), None)
    ref_col  = next((c for c in df.columns if any(k in c.lower()
                     for k in ['ref', 'chq', 'utr', 'hash'])), None)
    df['description'] = df[desc_col].astype(str).str.strip() if desc_col else ''
    df['ref_no']      = df[ref_col].astype(str).str.strip()  if ref_col  else ''
    df['source']      = 'uncategorized'

    return df.reset_index(drop=True)
