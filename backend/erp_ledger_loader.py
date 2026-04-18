"""
ERP Ledger Loader — Universal Auto-Detecting Parser
====================================================
Supports all major Indian ERP / accounting software exports:

  ERP / Source               Format              Detection Signal
  ─────────────────────────  ──────────────────  ─────────────────────────────────────
  Zoho Books                 Excel / CSV         'transaction_details' column
  Tally Prime / ERP 9        Excel / TXT         'vch type' OR 'voucher type' column
  Busy Accounting            Excel / CSV         'vch no.' + 'particulars' columns
  Marg ERP                   Excel               'narration' + 'vch no' columns
  QuickBooks (India)         CSV / Excel         'transaction type' + 'num' columns
  SAP Business One           Excel / CSV         'journal entry' / 'posting date' col
  Oracle NetSuite            CSV                 'document number' + 'memo' columns
  Microsoft Dynamics NAV     Excel               'document no.' + 'description' cols
  Miracle Accounting         Excel               'chq/ref no.' + 'particulars' cols
  ProfitBooks                CSV                 'payment_type' + 'reference' cols
  Generic bank ledger        Any                 Date + Debit/Credit column heuristic

All parsers normalise output to the same 7-column schema:
  date, description, ref_no, withdrawal, deposit, transaction_type, source

The 'source' column is always 'erp'.
"""

import io
import re
import logging
import pandas as pd
from pathlib import Path
from typing import Tuple, List, Optional

logger = logging.getLogger(__name__)


# ── Output schema ────────────────────────────────────────────────────────────
OUTPUT_COLS = ['date', 'description', 'ref_no', 'withdrawal', 'deposit',
               'transaction_type', 'source']

# ── Zoho transaction type labels ─────────────────────────────────────────────
ZOHO_TYPE_LABELS = {
    'customer_payment': 'Customer Payment',
    'vendor_payment':   'Vendor Payment',
    'expense':          'Expense',
    'expense_refund':   'Expense Refund',
    'transfer_fund':    'Fund Transfer',
    'journal':          'Journal',
    'bill':             'Bill',
    'invoice':          'Invoice',
}


# ════════════════════════════════════════════════════════════════════════════
# PUBLIC ENTRY POINT
# ════════════════════════════════════════════════════════════════════════════

def load_erp_ledger_from_bytes(
    file_bytes: bytes,
    filename: str
) -> Tuple[pd.DataFrame, List[str], Optional[str]]:
    """
    Load any ERP bank/cash ledger export.

    Returns:
        (df, messages, company_name)
        df columns: date, description, ref_no, withdrawal, deposit,
                    transaction_type, source
        company_name: extracted from file header if found, else None
    """
    messages: List[str] = []
    ext = Path(filename).suffix.lower()

    try:
        # ── Step 1: Read raw file ──────────────────────────────────────────
        df_raw, company_name = _read_raw(file_bytes, filename, ext)

        if df_raw is None or df_raw.empty:
            messages.append("No data found in ERP ledger file.")
            return pd.DataFrame(), messages, None

        messages.append(f"Loaded {len(df_raw)} raw rows from '{filename}'")

        # ── Step 2: Detect ERP type and parse ─────────────────────────────
        df, erp_type = _detect_and_parse(df_raw, file_bytes, filename)
        messages.append(f"Detected format: {erp_type}")
        logger.info(f"[ERP LOADER] Format detected: {erp_type}")

        if df is None or df.empty:
            # Log raw column names so misdetection is diagnosable instantly
            try:
                hdr_idx = _find_header_row(df_raw)
                if hdr_idx is not None:
                    raw_cols = [str(df_raw.iloc[hdr_idx, c]) for c in range(len(df_raw.columns))]
                    logger.warning(f"[ERP LOADER] Parse empty. Header row {hdr_idx} cols: {raw_cols[:10]}")
                else:
                    logger.warning("[ERP LOADER] Parse empty. No header row found in file.")
            except Exception:
                pass
            messages.append(
                "Could not parse ERP ledger. "
                "Please ensure the file is a standard account ledger export "
                "(Tally, Zoho, Busy, QuickBooks, SAP, etc.) with Date and "
                "Debit/Credit columns visible."
            )
            return pd.DataFrame(), messages, None

        # ── Step 3: Company name fallback ─────────────────────────────────
        if not company_name:
            company_name = _extract_company_name(df_raw, df)

        # ── Step 4: Final normalise & validate ────────────────────────────
        df = _ensure_output_schema(df)
        valid = df['date'].notna().sum()
        messages.append(f"Parsed {valid} valid transactions ({erp_type})")

        # ── Step 4b: Warn about future/past rows ──────────────────────────
        # Zoho Books sometimes includes the previous month's closing entry
        # AND next month's recurring entries in a single export.
        # These are correctly dropped by the date filter in server_standalone.py
        # but surfacing them early helps the user understand the row count change.
        try:
            if valid > 0:
                dated = df[df['date'].notna()].copy()
                dated['_month'] = pd.to_datetime(dated['date'], errors='coerce').dt.to_period('M')
                mode_month = dated['_month'].mode()
                if len(mode_month) > 0:
                    main_month = mode_month.iloc[0]
                    future_rows = dated[dated['_month'] > main_month]
                    past_rows   = dated[dated['_month'] < main_month]
                    if len(future_rows) > 0:
                        fut_amts = future_rows['deposit'].sum() + future_rows['withdrawal'].sum()
                        messages.append(
                            f"⚠️  ERP file contains {len(future_rows)} future-month row(s) "                            f"(Rs.{fut_amts:,.2f}) — these will be excluded by date filter. "                            f"Dates: {', '.join(str(d)[:10] for d in future_rows['date'].dt.date.unique()[:5])}"
                        )
                        logger.warning(
                            f"[ERP LOADER] {len(future_rows)} future-month rows detected — "                            f"will be dropped by date filter"
                        )
                    if len(past_rows) > 0:
                        messages.append(
                            f"⚠️  ERP file contains {len(past_rows)} prior-month row(s) — "                            f"these will be excluded by date filter."
                        )
        except Exception as _warn_exc:
            logger.debug(f"Future-row warning skipped: {_warn_exc}")

        logger.info(f"ERP loaded: {valid} txns, format={erp_type}, "
                    f"company={company_name}, file={filename}")
        logger.info(f"[ERP LOADER] ✓ {valid} rows ready for reconciliation")
        return df, messages, company_name

    except Exception as exc:
        logger.error(f"ERP load error [{filename}]: {exc}", exc_info=True)
        messages.append(f"ERP parse error: {exc}")
        return pd.DataFrame(), messages, None


# ════════════════════════════════════════════════════════════════════════════
# STEP 1 — RAW FILE READER
# ════════════════════════════════════════════════════════════════════════════

def _read_raw(
    file_bytes: bytes,
    filename: str,
    ext: str
) -> Tuple[Optional[pd.DataFrame], Optional[str]]:
    """
    Read the file into a raw DataFrame, preserving all rows including
    header metadata. Also attempt to extract company name from cell A1.
    Returns (df_raw, company_name_or_None).
    """
    company_name = None

    if ext in ('.xlsx', '.xls'):
        xl = pd.ExcelFile(io.BytesIO(file_bytes))
        for sheet in xl.sheet_names:
            df_peek = pd.read_excel(
                io.BytesIO(file_bytes), sheet_name=sheet,
                header=None, nrows=5
            )
            # Try to get company name from cell A1
            try:
                cell_a1 = str(df_peek.iloc[0, 0]).strip()
                if cell_a1 and cell_a1.lower() not in ('nan', 'none', 'date', ''):
                    candidate = cell_a1.split('\n')[0].strip()
                    # Accept if it looks like a company name (not a column heading)
                    if len(candidate) > 3 and not _looks_like_header_value(candidate):
                        company_name = candidate
            except Exception:
                pass

            # Read full sheet — header=None so we can auto-detect header row
            df_raw = pd.read_excel(
                io.BytesIO(file_bytes), sheet_name=sheet, header=None
            )
            if df_raw is not None and not df_raw.empty:
                return df_raw, company_name

        return pd.DataFrame(), company_name

    elif ext == '.csv':
        # Decode raw text
        raw_text, used_enc = None, 'utf-8-sig'
        for enc in ('utf-8-sig', 'utf-8', 'cp1252', 'latin-1'):
            try:
                raw_text = file_bytes.decode(enc)
                used_enc = enc
                break
            except Exception:
                continue
        if not raw_text:
            return pd.DataFrame(), None

        lines = raw_text.splitlines()

        # ── Keyword-based header detection (robust against commas in descriptions) ──
        # Scores each of the first 20 lines by how many financial-column keywords it
        # contains.  A line like "Date,Narration,Withdrawal,Deposit,Balance" will score
        # much higher than a data line even if the data line has more comma-separated
        # tokens (which fooled the old max-columns heuristic).
        _CSV_HDR_KW = [
            'date', 'txn date', 'value date', 'transaction date',
            'debit', 'credit', 'withdrawal', 'deposit', 'amount',
            'narration', 'particulars', 'description', 'details', 'remarks',
            'reference', 'ref no', 'cheque', 'balance', 'dr', 'cr',
            'voucher', 'vch', 'transaction', 'type', 'particulars',
        ]
        header_skip = 0
        best_score  = -1
        for i, line in enumerate(lines[:20]):
            line_l = line.lower()
            score  = sum(1 for kw in _CSV_HDR_KW if kw in line_l)
            if score > best_score:
                best_score  = score
                header_skip = i

        # If no keyword-rich row found, fall back to first non-empty row
        if best_score == 0:
            for i, line in enumerate(lines[:10]):
                if line.strip():
                    header_skip = i
                    break

        logger.info(f"ERP CSV: header row detected at line {header_skip} "
                    f"(score={best_score}), encoding={used_enc}")

        # Extract company name from rows above the header
        for i in range(header_skip):
            candidate = lines[i].strip().strip('"').strip(',')
            if (candidate and candidate.lower() not in ('nan', 'none', '')
                    and not _looks_like_header_value(candidate)):
                company_name = candidate.split('\n')[0].strip()
                break

        try:
            df_raw = pd.read_csv(
                io.BytesIO(file_bytes), header=None,
                skiprows=header_skip, encoding=used_enc, on_bad_lines='skip'
            )
            logger.info(f"ERP CSV raw rows: {len(df_raw)}, cols: {len(df_raw.columns)}")
            return df_raw, company_name
        except Exception as _e:
            logger.error(f"ERP CSV read failed: {_e}")
            return pd.DataFrame(), company_name

    elif ext in ('.txt', '.tsv'):
        for sep in ('\t', '|', ','):
            try:
                df_raw = pd.read_csv(
                    io.BytesIO(file_bytes), header=None,
                    sep=sep, encoding='utf-8-sig', on_bad_lines='skip'
                )
                if len(df_raw.columns) >= 3:
                    return df_raw, None
            except Exception:
                continue
        return pd.DataFrame(), None

    else:
        return pd.DataFrame(), None


# ════════════════════════════════════════════════════════════════════════════
# STEP 2 — ERP DETECTION & DISPATCH
# ════════════════════════════════════════════════════════════════════════════

def _detect_and_parse(
    df_raw: pd.DataFrame,
    file_bytes: bytes,
    filename: str
) -> Tuple[Optional[pd.DataFrame], str]:
    """
    Find the header row, normalise column names, detect ERP type, dispatch.
    Returns (parsed_df_or_None, erp_type_string).
    """
    header_row_idx = _find_header_row(df_raw)
    if header_row_idx is None:
        # Last resort — try treating row 0 as header
        header_row_idx = 0

    # Re-read with proper header
    df = df_raw.iloc[header_row_idx + 1:].copy()
    df.columns = [
        _norm_col(str(df_raw.iloc[header_row_idx, c]))
        for c in range(len(df_raw.columns))
    ]
    df = df.dropna(how='all').reset_index(drop=True)

    cols = set(df.columns)

    # ── Detection order: most-specific first ─────────────────────────────
    # 1. Zoho Books
    if 'transaction_details' in cols:
        return _parse_zoho(df), 'Zoho Books'

    # 2. Tally Prime / ERP 9
    if _has_any(cols, ['vch type', 'voucher type', 'vouchertype']):
        return _parse_tally(df), 'Tally Prime / ERP 9'

    # 3. Busy Accounting
    if _has_any(cols, ['vch no.', 'vch no', 'voucher no']):
        if _has_any(cols, ['particulars', 'narration']):
            return _parse_busy(df), 'Busy Accounting'

    # 4. Marg ERP
    if _has_any(cols, ['narration']) and _has_any(cols, ['vch no', 'voucher no']):
        return _parse_marg(df), 'Marg ERP'

    # 5. QuickBooks (India / Desktop)
    if _has_any(cols, ['transaction type', 'transactiontype']) and _has_any(cols, ['num', 'memo']):
        return _parse_quickbooks(df), 'QuickBooks'

    # 6. SAP Business One
    if _has_any(cols, ['posting date', 'doc. date', 'document date']):
        if _has_any(cols, ['journal entry', 'ref. no.', 'ref no', 'remarks']):
            return _parse_sap(df), 'SAP Business One'

    # 7. Oracle NetSuite
    if _has_any(cols, ['document number', 'memo']) and _has_any(cols, ['debit', 'credit']):
        if _has_any(cols, ['account', 'subsidiary']):
            return _parse_netsuite(df), 'Oracle NetSuite'

    # 8. Microsoft Dynamics / NAV / Business Central
    if _has_any(cols, ['document no.', 'document no', 'doc no']) and \
       _has_any(cols, ['description', 'narration']):
        return _parse_dynamics(df), 'Microsoft Dynamics'

    # 9. Miracle Accounting
    if _has_any(cols, ['chq/ref no.', 'chq/ref no', 'chq no']) and \
       _has_any(cols, ['particulars']):
        return _parse_miracle(df), 'Miracle Accounting'

    # 10. ProfitBooks
    if _has_any(cols, ['payment_type', 'payment type']) and \
       _has_any(cols, ['reference', 'ref']):
        return _parse_profitbooks(df), 'ProfitBooks'

    # 11. Vyapar
    if _has_any(cols, ['invoice no', 'invoice number']) and \
       _has_any(cols, ['payment mode', 'payment type']):
        return _parse_vyapar(df), 'Vyapar'

    # 12. Generic fallback — works for any standard Dr/Cr ledger
    result = _parse_generic(df)
    if result is not None and not result.empty:
        return result, 'Generic Ledger'

    return None, 'Unknown'


# ════════════════════════════════════════════════════════════════════════════
# HEADER ROW DETECTOR
# ════════════════════════════════════════════════════════════════════════════

# Keywords that strongly indicate a column header row
_HEADER_SIGNALS = [
    'date', 'debit', 'credit', 'withdrawal', 'deposit', 'amount',
    'narration', 'particulars', 'description', 'details', 'remarks',
    'vch', 'voucher', 'transaction', 'ref', 'reference', 'balance',
    'dr', 'cr', 'posting', 'document', 'journal', 'memo',
]

def _find_header_row(df_raw: pd.DataFrame) -> Optional[int]:
    """
    Scan first 20 rows for the row most likely to be a column header.
    Returns the integer row index (0-based), or None.
    """
    best_idx   = None
    best_score = 0

    for i in range(min(20, len(df_raw))):
        row_vals = [
            str(v).lower().strip()
            for v in df_raw.iloc[i]
            if pd.notna(v) and str(v).strip() not in ('', 'nan')
        ]
        row_str = ' '.join(row_vals)
        score   = sum(1 for sig in _HEADER_SIGNALS if sig in row_str)

        # Bonus: row has 'date' AND at least one amount-type keyword
        has_date   = any('date' in v for v in row_vals)
        has_amount = any(k in row_str for k in ['debit','credit','amount','withdrawal','deposit','dr','cr'])
        if has_date and has_amount:
            score += 5

        if score > best_score:
            best_score = score   # FIX: was `= i` (row index) — must be the score value
            best_idx   = i

    # Only trust it if it scored at least 2 keyword matches
    if best_idx is not None and best_score >= 2:
        return best_idx

    # Fallback: first row with >= 3 non-empty string cells
    for i in range(min(10, len(df_raw))):
        row_vals = [v for v in df_raw.iloc[i] if pd.notna(v)]
        str_vals = [v for v in row_vals if isinstance(v, str) and len(str(v).strip()) > 0]
        if len(str_vals) >= 3:
            return i

    return 0


# ════════════════════════════════════════════════════════════════════════════
# ERP-SPECIFIC PARSERS
# ════════════════════════════════════════════════════════════════════════════

# ── 1. Zoho Books ─────────────────────────────────────────────────────────

def _parse_zoho(df: pd.DataFrame) -> pd.DataFrame:
    """
    Zoho Books account_transactions export.
    Columns: date, transaction_details, transaction_type, reference_number,
             transaction_id, entity_number, debit, credit
    Zoho convention: debit = money IN to bank account (deposit)
                     credit = money OUT of bank account (withdrawal)
    """
    # Detect Opening Balance
    erp_opening_balance = None
    for _, row in df.iterrows():
        td = str(row.get('transaction_details', '') or '').strip().lower()
        if 'opening balance' in td:
            ob_dr = _amt(row.get('debit',  0))
            ob_cr = _amt(row.get('credit', 0))
            erp_opening_balance = ob_dr if ob_dr > 0 else (-ob_cr if ob_cr > 0 else 0.0)
            break

    records = []
    for _, row in df.iterrows():
        date = pd.to_datetime(row.get('date'), errors='coerce')
        if pd.isna(date):
            continue
        if 'opening balance' in str(row.get('transaction_details', '') or '').lower():
            continue

        debit  = _amt(row.get('debit',  0))
        credit = _amt(row.get('credit', 0))
        deposit    = debit
        withdrawal = credit

        ref       = _s(row.get('reference_number', ''))
        txn_id    = _s(row.get('transaction_id',   ''))
        desc      = _s(row.get('transaction_details', ''))
        txn_type  = _s(row.get('transaction_type', ''))
        entity_no = _s(row.get('entity_number',    ''))
        if entity_no:
            desc = f"{desc} {entity_no}".strip()

        records.append({
            'date':             date,
            'description':      desc,
            'ref_no':           ref or txn_id,
            'withdrawal':       withdrawal,
            'deposit':          deposit,
            'transaction_type': ZOHO_TYPE_LABELS.get(txn_type, txn_type or 'Unknown'),
            'source':           'erp',
        })

    df_out = pd.DataFrame(records)
    if erp_opening_balance is not None and not df_out.empty:
        df_out['_erp_opening_balance'] = erp_opening_balance
    return df_out


# ── 2. Tally Prime / ERP 9 ────────────────────────────────────────────────

def _parse_tally(df: pd.DataFrame) -> pd.DataFrame:
    """
    Tally ledger export (Excel or CSV).
    Common columns: date, particulars, vch type, vch no., debit, credit
    Tally DR/CR convention (ledger perspective):
      - DR = money going OUT of this account (withdrawal)
      - CR = money coming IN (deposit)
    Some Tally exports have a single 'amount' column with a Dr/Cr indicator column.
    """
    date_col = _find_col(df, ['date', 'txn date', 'voucher date'])
    desc_col = _find_col(df, ['particulars', 'narration', 'ledger', 'account name'])
    ref_col  = _find_col(df, ['vch no.', 'vch no', 'voucher no', 'voucher number', 'ref no', 'reference'])
    type_col = _find_col(df, ['vch type', 'voucher type', 'vouchertype', 'transaction type'])
    dr_col   = _find_col(df, ['debit', 'debit amount', 'dr amount'])
    cr_col   = _find_col(df, ['credit', 'credit amount', 'cr amount'])
    amt_col  = _find_col(df, ['amount'])
    drcr_col = _find_col(df, ['dr/cr', 'dr / cr', 'side', 'dr or cr'])

    if not date_col:
        return pd.DataFrame()

    records = []
    for _, row in df.iterrows():
        date = pd.to_datetime(row.get(date_col, ''), errors='coerce') if date_col else pd.NaT
        if pd.isna(date):
            continue

        desc = _s(row.get(desc_col, '')) if desc_col else ''
        ref  = _s(row.get(ref_col,  '')) if ref_col  else ''
        txn_type = _s(row.get(type_col, '')) if type_col else 'Unknown'

        # Skip summary / total rows
        if any(k in desc.lower() for k in ['opening balance', 'closing balance', 'total']):
            continue

        if dr_col and cr_col:
            dr_val = _amt(row.get(dr_col, 0))
            cr_val = _amt(row.get(cr_col, 0))
            withdrawal = dr_val
            deposit    = cr_val
        elif amt_col and drcr_col:
            amt    = _amt(row.get(amt_col, 0))
            side   = str(row.get(drcr_col, '') or '').strip().upper()
            withdrawal = amt if side in ('DR', 'D', 'DEBIT') else 0.0
            deposit    = amt if side in ('CR', 'C', 'CREDIT') else 0.0
        elif amt_col:
            raw = str(row.get(amt_col, '') or '').strip()
            # Tally sometimes uses negative for credit
            val = _amt_signed(raw)
            withdrawal = abs(val) if val < 0 else 0.0
            deposit    = val      if val > 0 else 0.0
        else:
            continue

        records.append({
            'date':             date,
            'description':      desc,
            'ref_no':           ref,
            'withdrawal':       withdrawal,
            'deposit':          deposit,
            'transaction_type': txn_type,
            'source':           'erp',
        })

    return pd.DataFrame(records)


# ── 3. Busy Accounting ────────────────────────────────────────────────────

def _parse_busy(df: pd.DataFrame) -> pd.DataFrame:
    """
    Busy Accounting ledger export.
    Columns: date, voucher no / vch no., particulars, debit, credit, balance
    """
    date_col = _find_col(df, ['date', 'voucher date'])
    desc_col = _find_col(df, ['particulars', 'narration', 'description'])
    ref_col  = _find_col(df, ['vch no.', 'vch no', 'voucher no', 'voucher number'])
    type_col = _find_col(df, ['voucher type', 'vch type', 'type'])
    dr_col   = _find_col(df, ['debit', 'debit amount'])
    cr_col   = _find_col(df, ['credit', 'credit amount'])

    if not date_col:
        return pd.DataFrame()

    records = []
    for _, row in df.iterrows():
        date = pd.to_datetime(row.get(date_col, ''), errors='coerce') if date_col else pd.NaT
        if pd.isna(date):
            continue

        desc     = _s(row.get(desc_col,  '')) if desc_col  else ''
        ref      = _s(row.get(ref_col,   '')) if ref_col   else ''
        txn_type = _s(row.get(type_col,  '')) if type_col  else 'Unknown'

        if any(k in desc.lower() for k in ['opening balance', 'closing balance', 'total', 'grand total']):
            continue

        dr_val = _amt(row.get(dr_col, 0)) if dr_col else 0.0
        cr_val = _amt(row.get(cr_col, 0)) if cr_col else 0.0

        records.append({
            'date':             date,
            'description':      desc,
            'ref_no':           ref,
            'withdrawal':       dr_val,
            'deposit':          cr_val,
            'transaction_type': txn_type,
            'source':           'erp',
        })

    return pd.DataFrame(records)


# ── 4. Marg ERP ───────────────────────────────────────────────────────────

def _parse_marg(df: pd.DataFrame) -> pd.DataFrame:
    """
    Marg ERP ledger export.
    Columns: date, vch no, narration/particulars, debit, credit
    """
    date_col = _find_col(df, ['date', 'txn date'])
    desc_col = _find_col(df, ['narration', 'particulars', 'description', 'remarks'])
    ref_col  = _find_col(df, ['vch no', 'voucher no', 'ref no', 'reference no'])
    dr_col   = _find_col(df, ['debit', 'debit amount'])
    cr_col   = _find_col(df, ['credit', 'credit amount'])
    type_col = _find_col(df, ['type', 'vch type', 'voucher type'])

    if not date_col:
        return pd.DataFrame()

    records = []
    for _, row in df.iterrows():
        date = pd.to_datetime(row.get(date_col, ''), errors='coerce') if date_col else pd.NaT
        if pd.isna(date):
            continue

        desc = _s(row.get(desc_col, '')) if desc_col else ''
        ref  = _s(row.get(ref_col,  '')) if ref_col  else ''
        txn_type = _s(row.get(type_col, 'Unknown')) if type_col else 'Unknown'

        if any(k in desc.lower() for k in ['opening balance', 'closing balance', 'total']):
            continue

        records.append({
            'date':             date,
            'description':      desc,
            'ref_no':           ref,
            'withdrawal':       _amt(row.get(dr_col, 0)) if dr_col else 0.0,
            'deposit':          _amt(row.get(cr_col, 0)) if cr_col else 0.0,
            'transaction_type': txn_type,
            'source':           'erp',
        })

    return pd.DataFrame(records)


# ── 5. QuickBooks ─────────────────────────────────────────────────────────

def _parse_quickbooks(df: pd.DataFrame) -> pd.DataFrame:
    """
    QuickBooks (India / Desktop) register export.
    Columns: date, transaction type, num, name, memo/description, amount, balance
    Amount is signed: positive = deposit, negative = withdrawal.
    """
    date_col  = _find_col(df, ['date', 'txn date'])
    desc_col  = _find_col(df, ['memo', 'description', 'name', 'payee'])
    ref_col   = _find_col(df, ['num', 'ref no', 'doc no', 'number'])
    type_col  = _find_col(df, ['transaction type', 'transactiontype', 'type'])
    amt_col   = _find_col(df, ['amount', 'amount (inr)', 'debit', 'credit'])
    debit_col = _find_col(df, ['debit'])
    cred_col  = _find_col(df, ['credit'])

    if not date_col:
        return pd.DataFrame()

    records = []
    for _, row in df.iterrows():
        date = pd.to_datetime(row.get(date_col, ''), errors='coerce') if date_col else pd.NaT
        if pd.isna(date):
            continue

        desc     = _s(row.get(desc_col,  '')) if desc_col  else ''
        ref      = _s(row.get(ref_col,   '')) if ref_col   else ''
        txn_type = _s(row.get(type_col,  '')) if type_col  else 'Unknown'

        if any(k in desc.lower() for k in ['opening balance', 'total']):
            continue

        if debit_col and cred_col:
            withdrawal = _amt(row.get(debit_col, 0))
            deposit    = _amt(row.get(cred_col,  0))
        elif amt_col:
            val        = _amt_signed(str(row.get(amt_col, 0) or 0))
            withdrawal = abs(val) if val < 0 else 0.0
            deposit    = val      if val > 0 else 0.0
        else:
            continue

        records.append({
            'date':             date,
            'description':      desc,
            'ref_no':           ref,
            'withdrawal':       withdrawal,
            'deposit':          deposit,
            'transaction_type': txn_type,
            'source':           'erp',
        })

    return pd.DataFrame(records)


# ── 6. SAP Business One ───────────────────────────────────────────────────

def _parse_sap(df: pd.DataFrame) -> pd.DataFrame:
    """
    SAP Business One journal export.
    Columns: posting date, doc. date, journal entry, ref. no., remarks/memo, debit, credit
    """
    date_col = _find_col(df, ['posting date', 'doc. date', 'document date', 'date'])
    desc_col = _find_col(df, ['remarks', 'memo', 'description', 'narration', 'details'])
    ref_col  = _find_col(df, ['ref. no.', 'ref no', 'reference', 'journal entry', 'doc no'])
    dr_col   = _find_col(df, ['debit', 'debit amount'])
    cr_col   = _find_col(df, ['credit', 'credit amount'])
    type_col = _find_col(df, ['transaction type', 'type', 'category'])

    if not date_col:
        return pd.DataFrame()

    records = []
    for _, row in df.iterrows():
        date = pd.to_datetime(row.get(date_col, ''), errors='coerce') if date_col else pd.NaT
        if pd.isna(date):
            continue

        desc = _s(row.get(desc_col, '')) if desc_col else ''
        ref  = _s(row.get(ref_col,  '')) if ref_col  else ''
        txn_type = _s(row.get(type_col, 'SAP Entry')) if type_col else 'SAP Entry'

        if any(k in desc.lower() for k in ['opening balance', 'total']):
            continue

        records.append({
            'date':             date,
            'description':      desc,
            'ref_no':           ref,
            'withdrawal':       _amt(row.get(dr_col, 0)) if dr_col else 0.0,
            'deposit':          _amt(row.get(cr_col, 0)) if cr_col else 0.0,
            'transaction_type': txn_type,
            'source':           'erp',
        })

    return pd.DataFrame(records)


# ── 7. Oracle NetSuite ────────────────────────────────────────────────────

def _parse_netsuite(df: pd.DataFrame) -> pd.DataFrame:
    """
    Oracle NetSuite transaction export.
    Columns: date, document number, memo, account, debit, credit, subsidiary
    """
    date_col = _find_col(df, ['date', 'transaction date'])
    desc_col = _find_col(df, ['memo', 'description', 'name', 'payee'])
    ref_col  = _find_col(df, ['document number', 'doc no', 'transaction id', 'reference'])
    dr_col   = _find_col(df, ['debit', 'debit amount'])
    cr_col   = _find_col(df, ['credit', 'credit amount'])
    type_col = _find_col(df, ['type', 'transaction type', 'category'])

    if not date_col:
        return pd.DataFrame()

    records = []
    for _, row in df.iterrows():
        date = pd.to_datetime(row.get(date_col, ''), errors='coerce') if date_col else pd.NaT
        if pd.isna(date):
            continue

        desc = _s(row.get(desc_col, '')) if desc_col else ''
        ref  = _s(row.get(ref_col,  '')) if ref_col  else ''
        txn_type = _s(row.get(type_col, 'NetSuite')) if type_col else 'NetSuite'

        if any(k in desc.lower() for k in ['opening balance', 'total']):
            continue

        records.append({
            'date':             date,
            'description':      desc,
            'ref_no':           ref,
            'withdrawal':       _amt(row.get(dr_col, 0)) if dr_col else 0.0,
            'deposit':          _amt(row.get(cr_col, 0)) if cr_col else 0.0,
            'transaction_type': txn_type,
            'source':           'erp',
        })

    return pd.DataFrame(records)


# ── 8. Microsoft Dynamics / NAV / Business Central ────────────────────────

def _parse_dynamics(df: pd.DataFrame) -> pd.DataFrame:
    """
    Microsoft Dynamics NAV / Business Central ledger export.
    Columns: posting date, document no., description, debit amount, credit amount
    """
    date_col = _find_col(df, ['posting date', 'date', 'document date'])
    desc_col = _find_col(df, ['description', 'narration', 'details', 'remarks'])
    ref_col  = _find_col(df, ['document no.', 'document no', 'doc no', 'reference', 'external document no.'])
    dr_col   = _find_col(df, ['debit amount', 'debit', 'dr amount'])
    cr_col   = _find_col(df, ['credit amount', 'credit', 'cr amount'])
    type_col = _find_col(df, ['document type', 'type', 'category'])

    if not date_col:
        return pd.DataFrame()

    records = []
    for _, row in df.iterrows():
        date = pd.to_datetime(row.get(date_col, ''), errors='coerce') if date_col else pd.NaT
        if pd.isna(date):
            continue

        desc = _s(row.get(desc_col, '')) if desc_col else ''
        ref  = _s(row.get(ref_col,  '')) if ref_col  else ''
        txn_type = _s(row.get(type_col, 'Dynamics')) if type_col else 'Dynamics'

        if any(k in desc.lower() for k in ['opening balance', 'total']):
            continue

        records.append({
            'date':             date,
            'description':      desc,
            'ref_no':           ref,
            'withdrawal':       _amt(row.get(dr_col, 0)) if dr_col else 0.0,
            'deposit':          _amt(row.get(cr_col, 0)) if cr_col else 0.0,
            'transaction_type': txn_type,
            'source':           'erp',
        })

    return pd.DataFrame(records)


# ── 9. Miracle Accounting ─────────────────────────────────────────────────

def _parse_miracle(df: pd.DataFrame) -> pd.DataFrame:
    """
    Miracle Accounting Software ledger export.
    Columns: date, chq/ref no., particulars, debit, credit, balance
    """
    date_col = _find_col(df, ['date', 'txn date'])
    desc_col = _find_col(df, ['particulars', 'narration', 'description'])
    ref_col  = _find_col(df, ['chq/ref no.', 'chq/ref no', 'chq no', 'ref no', 'reference'])
    dr_col   = _find_col(df, ['withdrawal', 'debit', 'debit amount', 'withdrawal amt', 'dr amount'])
    cr_col   = _find_col(df, ['deposit', 'credit', 'credit amount', 'deposit amt', 'cr amount'])
    type_col = _find_col(df, ['type', 'voucher type'])

    if not date_col:
        return pd.DataFrame()

    records = []
    for _, row in df.iterrows():
        date = pd.to_datetime(row.get(date_col, ''), errors='coerce') if date_col else pd.NaT
        if pd.isna(date):
            continue

        desc = _s(row.get(desc_col, '')) if desc_col else ''
        ref  = _s(row.get(ref_col,  '')) if ref_col  else ''
        txn_type = _s(row.get(type_col, 'Unknown')) if type_col else 'Unknown'

        if any(k in desc.lower() for k in ['opening balance', 'closing balance', 'total']):
            continue

        records.append({
            'date':             date,
            'description':      desc,
            'ref_no':           ref,
            'withdrawal':       _amt(row.get(dr_col, 0)) if dr_col else 0.0,
            'deposit':          _amt(row.get(cr_col, 0)) if cr_col else 0.0,
            'transaction_type': txn_type,
            'source':           'erp',
        })

    return pd.DataFrame(records)


# ── 10. ProfitBooks ───────────────────────────────────────────────────────

def _parse_profitbooks(df: pd.DataFrame) -> pd.DataFrame:
    """
    ProfitBooks accounting export.
    Columns: date, payment_type/payment type, reference, amount, description
    Amount is signed positive = receipt, negative = payment.
    """
    date_col = _find_col(df, ['date', 'transaction date'])
    desc_col = _find_col(df, ['description', 'narration', 'memo', 'notes'])
    ref_col  = _find_col(df, ['reference', 'ref no', 'document number'])
    type_col = _find_col(df, ['payment_type', 'payment type', 'type', 'category'])
    amt_col  = _find_col(df, ['amount', 'debit', 'credit'])
    dr_col   = _find_col(df, ['debit', 'debit amount'])
    cr_col   = _find_col(df, ['credit', 'credit amount'])

    if not date_col:
        return pd.DataFrame()

    records = []
    for _, row in df.iterrows():
        date = pd.to_datetime(row.get(date_col, ''), errors='coerce') if date_col else pd.NaT
        if pd.isna(date):
            continue

        desc = _s(row.get(desc_col, '')) if desc_col else ''
        ref  = _s(row.get(ref_col,  '')) if ref_col  else ''
        txn_type = _s(row.get(type_col, 'Unknown')) if type_col else 'Unknown'

        if any(k in desc.lower() for k in ['opening balance', 'total']):
            continue

        if dr_col and cr_col:
            withdrawal = _amt(row.get(dr_col, 0))
            deposit    = _amt(row.get(cr_col, 0))
        elif amt_col:
            val        = _amt_signed(str(row.get(amt_col, 0) or 0))
            withdrawal = abs(val) if val < 0 else 0.0
            deposit    = val      if val > 0 else 0.0
        else:
            continue

        records.append({
            'date':             date,
            'description':      desc,
            'ref_no':           ref,
            'withdrawal':       withdrawal,
            'deposit':          deposit,
            'transaction_type': txn_type,
            'source':           'erp',
        })

    return pd.DataFrame(records)


# ── 11. Vyapar ────────────────────────────────────────────────────────────

def _parse_vyapar(df: pd.DataFrame) -> pd.DataFrame:
    """
    Vyapar accounting (popular with small Indian businesses).
    Columns: date, invoice no, payment mode, description, amount, type (in/out)
    """
    date_col  = _find_col(df, ['date', 'transaction date'])
    desc_col  = _find_col(df, ['description', 'narration', 'notes', 'party name', 'name'])
    ref_col   = _find_col(df, ['invoice no', 'invoice number', 'ref no', 'reference'])
    type_col  = _find_col(df, ['type', 'payment type', 'transaction type', 'payment mode'])
    amt_col   = _find_col(df, ['amount', 'total amount', 'net amount'])
    dr_col    = _find_col(df, ['debit', 'outflow', 'payment', 'paid'])
    cr_col    = _find_col(df, ['credit', 'inflow', 'receipt', 'received'])

    if not date_col:
        return pd.DataFrame()

    records = []
    for _, row in df.iterrows():
        date = pd.to_datetime(row.get(date_col, ''), errors='coerce') if date_col else pd.NaT
        if pd.isna(date):
            continue

        desc = _s(row.get(desc_col, '')) if desc_col else ''
        ref  = _s(row.get(ref_col,  '')) if ref_col  else ''
        txn_type = _s(row.get(type_col, 'Unknown')) if type_col else 'Unknown'

        if any(k in desc.lower() for k in ['opening balance', 'total']):
            continue

        if dr_col and cr_col:
            withdrawal = _amt(row.get(dr_col, 0))
            deposit    = _amt(row.get(cr_col, 0))
        elif amt_col:
            # Vyapar uses "type" = "out" / "in" to indicate direction
            val  = _amt(row.get(amt_col, 0))
            t    = txn_type.lower()
            withdrawal = val if any(k in t for k in ['out', 'pay', 'expense', 'debit']) else 0.0
            deposit    = val if any(k in t for k in ['in',  'rec', 'income',  'credit']) else 0.0
            if withdrawal == 0 and deposit == 0:
                deposit = val   # default to deposit if direction unknown
        else:
            continue

        records.append({
            'date':             date,
            'description':      desc,
            'ref_no':           ref,
            'withdrawal':       withdrawal,
            'deposit':          deposit,
            'transaction_type': txn_type,
            'source':           'erp',
        })

    return pd.DataFrame(records)


# ── 12. Generic Fallback ──────────────────────────────────────────────────

def _parse_generic(df: pd.DataFrame) -> Optional[pd.DataFrame]:
    """
    Last-resort parser: any spreadsheet with a date column and debit/credit columns.
    Handles single-amount + Dr/Cr indicator column as well as separate debit/credit cols.
    Also detects Kotak Books CSV polarity inversion.
    Covers: Federal Bank, Fi, HDFC, ICICI, SBI, Axis, Kotak — any standard Indian
    bank ledger or ERP export not matched by a specific parser above.
    """
    date_col = _find_col(df, [
        'date', 'txn date', 'posting date', 'transaction date', 'value date',
        'value dt', 'txndate', 'trans date', 'tran date', 'trans. date',
    ])
    desc_col = _find_col(df, [
        'description', 'narration', 'particulars', 'details', 'remarks', 'memo',
        'title', 'transaction details', 'transaction description', 'narr',
        'trans details', 'tran details', 'particular',
    ])
    ref_col  = _find_col(df, [
        'ref', 'ref no', 'reference', 'chq', 'utr', 'cheque no',
        'cheque number', 'ref no./cheque no.', 'chq/ref no.', 'transaction id',
        'trans id', 'txn id', 'instrument no', 'instr no',
    ])
    dr_col   = _find_col(df, [
        'withdrawal', 'debit', 'debit amount', 'dr amount', 'paid',
        'withdrawal amt', 'withdrawal amt (inr)', 'withdrawal amt (inr )',
        'debit amt', 'dr', 'dr amt', 'amount (dr)', 'withdraw',
    ])
    cr_col   = _find_col(df, [
        'deposit', 'credit', 'credit amount', 'cr amount', 'received',
        'deposit amt', 'deposit amt (inr)', 'deposit amt (inr )',
        'credit amt', 'cr', 'cr amt', 'amount (cr)', 'receive',
    ])
    amt_col  = _find_col(df, ['amount', 'net amount', 'total', 'transaction amount'])
    drcr_col = _find_col(df, [
        'dr/cr', 'dr / cr', 'cr/dr', 'side', 'direction', 'dr or cr',
        'type', 'tran type', 'transaction type', 'debit/credit',
    ])
    type_col = _find_col(df, ['transaction type', 'voucher type', 'vch type', 'category', 'tran type'])

    if not date_col:
        return None

    # If dr_col and cr_col resolved to the same column, it's a Dr/Cr indicator — treat as drcr_col
    if dr_col and cr_col and dr_col == cr_col:
        if not drcr_col:
            drcr_col = dr_col
        dr_col, cr_col = None, None

    # Detect Kotak Books CSV polarity inversion
    # "Debit Amount" col actually holds inflows, "Credit Amount" holds outflows
    swap = False
    if dr_col and cr_col:
        if 'debit amount' in dr_col and 'credit amount' in cr_col:
            dr_col, cr_col = cr_col, dr_col
            swap = True
            logger.info("Generic: detected Kotak Books Dr/Cr inversion — swapped")

    records = []
    for _, row in df.iterrows():
        date = pd.to_datetime(row.get(date_col, ''), errors='coerce') if date_col else pd.NaT
        if pd.isna(date):
            continue

        desc = _s(row.get(desc_col, '')) if desc_col else ''
        ref  = _s(row.get(ref_col,  '')) if ref_col  else ''
        txn_type = _s(row.get(type_col, 'Unknown')) if type_col else 'Unknown'

        if any(k in desc.lower() for k in ['opening balance', 'closing balance', 'total', 'grand total']):
            continue

        if dr_col and cr_col:
            withdrawal = _amt(row.get(dr_col, 0))
            deposit    = _amt(row.get(cr_col, 0))
        elif amt_col and drcr_col:
            amt    = _amt(row.get(amt_col, 0))
            side   = str(row.get(drcr_col, '') or '').strip().upper()
            withdrawal = amt if side in ('DR', 'D', 'DEBIT', 'WITHDRAWAL') else 0.0
            deposit    = amt if side in ('CR', 'C', 'CREDIT', 'DEPOSIT')   else 0.0
        elif amt_col:
            val        = _amt_signed(str(row.get(amt_col, '') or ''))
            withdrawal = abs(val) if val < 0 else 0.0
            deposit    = val      if val > 0 else 0.0
        else:
            continue

        records.append({
            'date':             date,
            'description':      desc,
            'ref_no':           ref,
            'withdrawal':       withdrawal,
            'deposit':          deposit,
            'transaction_type': txn_type,
            'source':           'erp',
        })

    return pd.DataFrame(records) if records else None


# ════════════════════════════════════════════════════════════════════════════
# COMPANY NAME EXTRACTOR
# ════════════════════════════════════════════════════════════════════════════

def _extract_company_name(df_raw: pd.DataFrame, df_parsed: pd.DataFrame) -> Optional[str]:
    """
    Try to find company name:
    1. Scan first 5 rows of raw file for an ALL-CAPS / Title-Case name
    2. Look for explicit 'company' / 'organization' column in parsed df
    """
    # Scan raw header rows
    skip = ['date', 'debit', 'credit', 'amount', 'balance', 'narration',
            'particulars', 'description', 'voucher', 'total', 'opening', 'closing',
            'reference', 'type', 'sl', 'no', 'sr', 'withdrawal', 'deposit',
            'chq', 'ref', 'utr', 'cheque', 'value', 'posting', 'remarks',
            'memo', 'particular', 'transaction', 'name', 'ledger', 'account']

    for i in range(min(5, len(df_raw))):
        for val in df_raw.iloc[i]:
            s = str(val).strip()
            if not s or s.lower() in ('nan', 'none'):
                continue
            s_lower = s.lower()
            if any(k in s_lower for k in skip):
                continue
            # Accept: length 4–80, looks like a name (not a number/date)
            if 4 <= len(s) <= 80 and not re.match(r'^[\d,.\-/]+$', s):
                return s.split('\n')[0].strip()

    # Scan parsed df for explicit company column
    if df_parsed is not None and not df_parsed.empty:
        for col in df_parsed.columns:
            if col.lower() in ('company', 'company name', 'organization', 'entity'):
                val = df_parsed[col].dropna().astype(str)
                if not val.empty:
                    return val.iloc[0].strip()

    return None


def extract_company_name_from_erp(df) -> Optional[str]:
    """Public alias for backward compatibility with server_standalone.py."""
    return _extract_company_name(pd.DataFrame(), df)


# ════════════════════════════════════════════════════════════════════════════
# SCHEMA ENFORCER
# ════════════════════════════════════════════════════════════════════════════

def _ensure_output_schema(df: pd.DataFrame) -> pd.DataFrame:
    """
    Ensure df has all required output columns with correct types.
    Missing columns are added with sensible defaults.
    """
    if df is None or df.empty:
        return pd.DataFrame(columns=OUTPUT_COLS)

    # Date
    if 'date' in df.columns:
        df['date'] = pd.to_datetime(df['date'], errors='coerce')
    else:
        df['date'] = pd.NaT

    # Amounts
    for col in ('withdrawal', 'deposit'):
        if col in df.columns:
            df[col] = pd.to_numeric(df[col], errors='coerce').fillna(0.0)
        else:
            df[col] = 0.0

    # Strings
    for col in ('description', 'ref_no', 'transaction_type', 'source'):
        if col in df.columns:
            df[col] = df[col].fillna('').astype(str).str.strip()
        else:
            default = 'erp' if col == 'source' else ''
            df[col] = default

    # Drop rows with no date
    df = df.dropna(subset=['date']).reset_index(drop=True)

    return df


# ════════════════════════════════════════════════════════════════════════════
# UTILITY HELPERS
# ════════════════════════════════════════════════════════════════════════════

def _norm_col(s: str) -> str:
    """Normalise a column name: lowercase, strip, collapse spaces."""
    return re.sub(r'\s+', ' ', str(s).lower().strip().replace('\n', ' '))


def _find_col(df: pd.DataFrame, candidates: List[str]) -> Optional[str]:
    """
    Return the first df column whose normalised name matches any candidate
    (substring or exact). Case-insensitive.
    """
    cols_norm = {c: _norm_col(c) for c in df.columns}
    for cand in candidates:
        cand_n = _norm_col(cand)
        # Exact match first
        for orig, norm in cols_norm.items():
            if norm == cand_n:
                return orig
        # Substring match
        for orig, norm in cols_norm.items():
            if cand_n in norm:
                return orig
    return None


def _has_any(cols: set, candidates: List[str]) -> bool:
    """Check if any candidate (substring) appears in the column set."""
    cols_lower = {_norm_col(c) for c in cols}
    return any(
        any(cand in col for col in cols_lower)
        for cand in candidates
    )


def _s(val) -> str:
    """Safe string conversion, replacing nan/None with empty string."""
    s = str(val).strip() if val is not None else ''
    return '' if s.lower() in ('nan', 'none', 'nat') else s


def _amt(val) -> float:
    """Parse amount from string/number, always returns non-negative float."""
    if val is None or (isinstance(val, float) and pd.isna(val)):
        return 0.0
    try:
        return abs(float(str(val).replace(',', '').replace(' ', '').replace('−', '-').strip()))
    except (ValueError, TypeError):
        return 0.0


def _amt_signed(val) -> float:
    """Parse amount preserving sign (for single-column signed-amount formats)."""
    if val is None or (isinstance(val, float) and pd.isna(val)):
        return 0.0
    try:
        return float(str(val).replace(',', '').replace(' ', '').replace('−', '-').strip())
    except (ValueError, TypeError):
        return 0.0


def _looks_like_header_value(s: str) -> bool:
    """Return True if the string looks like a column header, not a company name."""
    header_words = ['date', 'debit', 'credit', 'amount', 'balance', 'particulars',
                    'narration', 'description', 'voucher', 'reference', 'type']
    s_lower = s.lower()
    return any(w in s_lower for w in header_words)
