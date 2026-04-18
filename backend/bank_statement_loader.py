"""
Bank Statement Loader
Parses bank statements from PDF and Excel/CSV formats.
Normalizes to: date, description, ref_no, withdrawal, deposit, balance

PDF Strategy:
  1. Try pdfplumber text extraction (fast, works for text-based PDFs)
  2. If no text found, use easyocr (pip install easyocr — no Tesseract/Poppler needed)
"""

import re
import io
import logging
import numpy as np
import pandas as pd
from pathlib import Path
from typing import Tuple, List, Optional

logger = logging.getLogger(__name__)


def extract_company_name_from_bank(df: pd.DataFrame) -> Optional[str]:
    if df is None or df.empty:
        return None
    for col in df.columns:
        if col.lower().strip() in ['account name', 'account holder', 'company', 'customer name']:
            val = df[col].dropna().astype(str)
            if not val.empty:
                return val.iloc[0].strip().upper()
    return None


def load_bank_statement_from_bytes(file_bytes: bytes, filename: str) -> Tuple[pd.DataFrame, List[str]]:
    messages = []
    ext = Path(filename).suffix.lower()

    if ext == '.pdf':
        df, msgs = _load_from_pdf(file_bytes, filename)
        bank_meta = {}
    elif ext in ('.xlsx', '.xls'):
        df, msgs = _load_from_excel(file_bytes, filename)
        bank_meta = _extract_bank_meta_from_excel(file_bytes)
    elif ext == '.csv':
        df, msgs = _load_from_csv(file_bytes, filename)
        bank_meta = _extract_bank_meta_from_csv(file_bytes)
    else:
        messages.append(f"Unsupported format: {ext}")
        return pd.DataFrame(), messages

    messages.extend(msgs)
    if df.empty:
        return df, messages

    df = _normalize(df)
    logger.info(f"[BANK LOADER] Final rows after normalize: {len(df)}")

    if df.empty:
        logger.warning("[BANK LOADER] Data became empty after normalization (date parsing issue)")
        messages.append("No valid transactions found after parsing (check date format)")
        return df, messages

    # If meta not found in header, derive from data date range
    if not bank_meta.get('period') and not df.empty and 'date' in df.columns:
        dates = df['date'].dropna()
        if not dates.empty:
            d_from = dates.min().to_pydatetime()
            d_to   = dates.max().to_pydatetime()
            bank_meta['period_from'] = d_from.strftime('%d/%m/%Y')
            bank_meta['period_to']   = d_to.strftime('%d/%m/%Y')
            bank_meta['period']      = _smart_period_label_bank(d_from, d_to)

    # ── Derive Opening & Closing Balance from data ──────────────────────────
    # Opening Balance = balance just before first transaction:
    #   OB = first_row.balance − first_row.deposit + first_row.withdrawal
    # Closing Balance = balance after last transaction row.
    if not df.empty and 'balance' in df.columns:
        try:
            first = df.iloc[0]
            last  = df.iloc[-1]
            ob = round(float(first['balance']) - float(first.get('deposit', 0) or 0)
                              + float(first.get('withdrawal', 0) or 0), 2)
            cb = round(float(last['balance']), 2)
            if ob >= 0:
                bank_meta['opening_balance'] = ob
            if cb >= 0:
                bank_meta['closing_balance'] = cb
        except Exception as _e:
            logger.debug(f"OB/CB derivation skipped: {_e}")

    # Stamp meta onto df as hidden columns
    for key in ('account_name', 'period', 'period_from', 'period_to',
                'opening_balance', 'closing_balance'):
        val = bank_meta.get(key)
        if val is not None and val != '':
            df[f'_bank_{key}'] = val

    logger.info(f"Bank statement loaded: {len(df)} transactions from {filename}, meta={bank_meta}")
    return df, messages


def _smart_period_label_bank(d_from, d_to) -> str:
    diff_days = (d_to - d_from).days
    if diff_days >= 355:
        fy = d_from.year if d_from.month >= 4 else d_from.year - 1
        return f"FY {fy}–{str(fy + 1)[2:]}"
    if diff_days >= 165:
        if d_from.month == 4:
            return f"H1 Apr–Sep {d_from.year}"
        if d_from.month == 10:
            return f"H2 Oct–Mar {d_from.year}"
        return f"Half Year {d_from.strftime('%b %Y')} – {d_to.strftime('%b %Y')}"
    if diff_days >= 80:
        q_map = {4: 'Q1', 7: 'Q2', 10: 'Q3', 1: 'Q4'}
        q = q_map.get(d_from.month)
        fy = d_from.year if d_from.month >= 4 else d_from.year - 1
        if q:
            return f"{q} FY{fy}–{str(fy + 1)[2:]}"
        return f"Quarter {d_from.strftime('%b')}–{d_to.strftime('%b %Y')}"
    if d_from.month == d_to.month and d_from.year == d_to.year:
        return d_from.strftime('%B %Y')
    return f"{d_from.strftime('%b %Y')} – {d_to.strftime('%b %Y')}"


def _extract_bank_meta_from_csv(file_bytes: bytes) -> dict:
    """Scan first 20 rows of a bank CSV for account holder name and period.
    Kotak CSV: row 2 = PUNIT AGARWAL, row 5 = Period,From 01/04/2024 To 31/03/2025"""
    meta = {'account_name': '', 'period': '', 'period_from': '', 'period_to': ''}
    try:
        raw = file_bytes.decode('utf-8-sig', errors='replace')
        lines = raw.splitlines()[:20]
        skip_kw = ['account', 'period', 'branch', 'currency', 'ifsc', 'micr',
                   'nominee', 'joint', 'cust', 'statement', 'flat', 'floor',
                   'enclave', 'nagar', 'road', 'street', 'city', 'pin',
                   'orissa', 'india', 'khorda', 'bhubaneswar', 'bomikhal', 'gayatree']
        for line in lines:
            pm = re.search(r'From\s+(\d{2}/\d{2}/\d{4})\s+To\s+(\d{2}/\d{2}/\d{4})', line)
            if pm:
                meta['period_from'] = pm.group(1)
                meta['period_to']   = pm.group(2)
                try:
                    from datetime import datetime as _dt
                    d_from = _dt.strptime(pm.group(1), '%d/%m/%Y')
                    d_to   = _dt.strptime(pm.group(2), '%d/%m/%Y')
                    meta['period'] = _smart_period_label_bank(d_from, d_to)
                except Exception:
                    pass
                continue
            stripped = re.sub(r'[",]', '', line).strip()
            if (stripped
                    and not re.search(r'\d{2}[/-]\d{2}[/-]\d{4}', stripped)
                    and not any(k in stripped.lower() for k in skip_kw)
                    and not meta['account_name']
                    and re.match(r'^[A-Z][A-Z ]{3,}$', stripped)):
                meta['account_name'] = stripped
    except Exception:
        pass
    return meta


def _extract_bank_meta_from_excel(file_bytes: bytes) -> dict:
    """Scan first 20 rows of an Excel bank statement for name and period."""
    meta = {'account_name': '', 'period': '', 'period_from': '', 'period_to': ''}
    try:
        df_raw = pd.read_excel(io.BytesIO(file_bytes), header=None, nrows=20)
        for _, row in df_raw.iterrows():
            row_str = ' '.join(str(v) for v in row if pd.notna(v))
            pm = re.search(r'From\s+(\d{2}/\d{2}/\d{4})\s+To\s+(\d{2}/\d{2}/\d{4})', row_str)
            if pm:
                meta['period_from'] = pm.group(1)
                meta['period_to']   = pm.group(2)
                try:
                    from datetime import datetime as _dt
                    d_from = _dt.strptime(pm.group(1), '%d/%m/%Y')
                    d_to   = _dt.strptime(pm.group(2), '%d/%m/%Y')
                    meta['period'] = _smart_period_label_bank(d_from, d_to)
                except Exception:
                    pass
            for v in row:
                if pd.notna(v):
                    s = str(v).strip()
                    if re.match(r'^[A-Z][A-Z ]{3,}$', s) and not meta['account_name']:
                        meta['account_name'] = s
    except Exception:
        pass
    return meta


# ── PDF Parser ─────────────────────────────────────────────────────────────

def _load_from_pdf(file_bytes: bytes, filename: str) -> Tuple[pd.DataFrame, List[str]]:
    messages = []
    try:
        import pdfplumber
    except ImportError:
        messages.append("pdfplumber not installed. Run: pip install pdfplumber")
        return pd.DataFrame(), messages

    # Check if PDF has a real text layer
    has_text = False
    try:
        with pdfplumber.open(io.BytesIO(file_bytes)) as pdf:
            for page in pdf.pages[:2]:
                if len(page.chars) > 10:
                    has_text = True
                    break
    except Exception as e:
        messages.append(f"PDF open error: {e}")
        return pd.DataFrame(), messages

    if has_text:
        logger.info("PDF has text layer — using direct extraction")
        df, msgs = _extract_pdf_text(file_bytes)
        messages.extend(msgs)
        if not df.empty:
            return df, messages
        messages.append("Text extraction yielded no results, trying OCR...")

    # Image-based PDF — use easyocr
    logger.info("PDF has no text layer — falling back to easyocr")
    messages.append("Image-based PDF detected — running OCR (first run downloads model ~100MB, then offline)...")
    df, msgs = _extract_pdf_easyocr(file_bytes)
    messages.extend(msgs)
    return df, messages


def _extract_pdf_text(file_bytes: bytes) -> Tuple[pd.DataFrame, List[str]]:
    """Extract from text-based PDF using pdfplumber."""
    import pdfplumber
    messages = []
    rows = []
    try:
        with pdfplumber.open(io.BytesIO(file_bytes)) as pdf:
            for page in pdf.pages:
                tables = page.extract_tables()
                for table in tables:
                    for row in table:
                        if not row:
                            continue
                        row = [str(c).strip() if c else '' for c in row]
                        if any(h in (row[0] or '').lower() for h in ['#', 'date', 'sr', 'sl']):
                            continue
                        if sum(1 for c in row if c) < 4:
                            continue
                        rows.append(row)
        if not rows:
            messages.append("No table data found in PDF text layer.")
            return pd.DataFrame(), messages
        df = _parse_kotak_rows(rows)
        return df, messages
    except Exception as e:
        messages.append(f"PDF text extract error: {e}")
        return pd.DataFrame(), messages


def _extract_pdf_easyocr(file_bytes: bytes) -> Tuple[pd.DataFrame, List[str]]:
    """
    Render PDF pages via pdfplumber → numpy arrays → easyocr.
    Pure pip install, no Tesseract or Poppler needed.
    """
    messages = []

    try:
        import easyocr
    except ImportError:
        messages.append(
            "easyocr not installed. Run in your backend folder:\n"
            "  pip install easyocr\n"
            "(Downloads OCR model ~100MB on first run, then works offline.)"
        )
        return pd.DataFrame(), messages

    try:
        import pdfplumber
        from PIL import Image
    except ImportError as e:
        messages.append(f"Missing library: {e}")
        return pd.DataFrame(), messages

    # Init reader once (downloads model on first use)
    logger.info("Initialising easyocr reader (first run may take a minute to download model)...")
    try:
        reader = easyocr.Reader(['en'], gpu=False, verbose=False)
    except Exception as e:
        messages.append(f"easyocr init failed: {e}")
        return pd.DataFrame(), messages

    all_lines = []

    try:
        with pdfplumber.open(io.BytesIO(file_bytes)) as pdf:
            total = len(pdf.pages)
            for page_num, page in enumerate(pdf.pages):
                # Skip last 2 pages (Account Summary + Important Information)
                if page_num >= total - 2 and total > 3:
                    continue

                # Render to PIL image then numpy array
                img_obj = page.to_image(resolution=200)
                buf = io.BytesIO()
                img_obj.save(buf, format='PNG')
                buf.seek(0)
                pil_img = Image.open(buf).convert('RGB')
                np_img  = np.array(pil_img)

                logger.info(f"OCR: reading page {page_num+1}/{total}...")
                results = reader.readtext(np_img, detail=1, paragraph=False)

                # Sort by vertical position (top→bottom), then horizontal (left→right)
                results.sort(key=lambda r: (r[0][0][1], r[0][0][0]))

                # Group into lines by y-coordinate proximity
                lines = _group_into_lines(results)
                logger.info(f"Page {page_num+1}: {len(lines)} text lines extracted")
                all_lines.extend(lines)

    except Exception as e:
        messages.append(f"PDF render/OCR error: {e}")
        return pd.DataFrame(), messages

    if not all_lines:
        messages.append("OCR found no text. PDF may be too low quality.")
        return pd.DataFrame(), messages

    # Parse lines into transaction records
    records = _parse_ocr_lines_kotak(all_lines)

    if not records:
        messages.append("OCR read text but could not find transaction rows.")
        return pd.DataFrame(), messages

    df = pd.DataFrame(records)
    messages.append(f"OCR successfully extracted {len(df)} transactions from PDF.")
    logger.info(f"easyocr total: {len(df)} transactions")
    return df, messages


def _group_into_lines(results: list, y_tolerance: int = 10) -> List[List[str]]:
    """Group OCR word results into lines based on y-coordinate proximity."""
    if not results:
        return []

    lines = []
    current_line = [results[0][1]]
    current_y    = results[0][0][0][1]  # top-left y of first word

    for bbox, text, conf in results[1:]:
        word_y = bbox[0][1]
        if abs(word_y - current_y) <= y_tolerance:
            current_line.append(text)
        else:
            lines.append(current_line)
            current_line = [text]
            current_y    = word_y

    if current_line:
        lines.append(current_line)

    return lines


def _parse_ocr_lines_kotak(lines: List[List[str]]) -> list:
    """
    Parse OCR line groups into Kotak transaction records.
    Kotak format: # | Date | Description | Ref | Withdrawal | Deposit | Balance
    """
    records = []
    date_pat = re.compile(
        r'\b(\d{1,2}\s+(?:Jan|Feb|Mar|Apr|May|Jun|Jul|Aug|Sep|Oct|Nov|Dec)\s+\d{4})\b',
        re.IGNORECASE
    )
    amt_pat = re.compile(r'\b\d{1,3}(?:,\d{2,3})+(?:\.\d{2})?\b|\b\d{4,}(?:\.\d{2})?\b')

    i = 0
    while i < len(lines):
        line_words = lines[i]
        line_str   = ' '.join(line_words)

        date_match = date_pat.search(line_str)
        if not date_match:
            i += 1
            continue

        # Possibly multi-line description — merge next line if it has no date
        full_words = list(line_words)
        if i + 1 < len(lines):
            next_str = ' '.join(lines[i+1])
            if not date_pat.search(next_str) and not _looks_like_amount_only(next_str):
                full_words += lines[i+1]
                i += 1  # consume next line too

        full_str = ' '.join(full_words)
        date_str = date_match.group(1)

        # Skip opening balance
        if 'opening balance' in full_str.lower():
            i += 1
            continue

        amounts = amt_pat.findall(full_str)
        # Remove the date digits from amount candidates
        amounts = [a for a in amounts if ',' in a or '.' in a]

        # Ref number: long alphanumeric token
        ref = ''
        ref_pat = re.compile(r'\b([A-Z]{3,}[A-Z0-9-]{6,}|[0-9]{10,})\b')
        ref_match = ref_pat.search(full_str)
        if ref_match:
            ref = ref_match.group(1)

        # Description: words between date and ref/amounts
        desc_words = []
        for w in full_words:
            if date_pat.search(w): continue
            if amt_pat.search(w) and (',' in w or '.' in w): continue
            if ref and w == ref: continue
            if re.match(r'^\d{1,3}$', w): continue  # row numbers
            desc_words.append(w)
        desc = ' '.join(desc_words).strip()

        # Assign amounts: last=balance, others=withdrawal or deposit
        withdrawal = deposit = balance = ''
        if len(amounts) >= 3:
            withdrawal = amounts[-3]
            deposit    = amounts[-2]
            balance    = amounts[-1]
        elif len(amounts) == 2:
            if _is_debit(desc):
                withdrawal = amounts[0]
            else:
                deposit = amounts[0]
            balance = amounts[1]
        elif len(amounts) == 1:
            balance = amounts[0]

        records.append({
            'raw_date':    date_str,
            'description': desc,
            'ref_no':      ref,
            'withdrawal':  withdrawal,
            'deposit':     deposit,
            'balance':     balance,
        })
        i += 1

    return records


def _is_debit(desc: str) -> bool:
    debit_keywords = ['sweep transfer', 'to [', 'payment', 'charges', 'pci/', 'lpr/']
    desc_l = desc.lower()
    return any(k in desc_l for k in debit_keywords)


def _looks_like_amount_only(line_str: str) -> bool:
    return bool(re.match(r'^[\d,.\s]+$', line_str.strip()))


def _parse_kotak_rows(rows: list) -> pd.DataFrame:
    records = []
    col_map = {'date': 1, 'desc': 2, 'ref': 3, 'withdrawal': 4, 'deposit': 5, 'balance': 6}

    for row in rows[:3]:
        row_lower = [str(c).lower() if c else '' for c in row]
        row_str = ' '.join(row_lower)
        if 'withdrawal' in row_str or 'deposit' in row_str:
            for i, c in enumerate(row_lower):
                if 'date' in c:                                                col_map['date'] = i
                elif 'description' in c or 'narr' in c or 'particular' in c:  col_map['desc'] = i
                elif 'chq' in c or 'ref' in c:                                 col_map['ref'] = i
                elif 'withdrawal' in c or 'dr' in c:                           col_map['withdrawal'] = i
                elif 'deposit' in c or 'cr' in c:                              col_map['deposit'] = i
                elif 'balance' in c or 'bal' in c:                             col_map['balance'] = i
            break

    for row in rows:
        if not row:
            continue
        while len(row) <= max(col_map.values()):
            row.append('')

        def get(key):
            idx = col_map.get(key, -1)
            if idx < 0 or idx >= len(row): return ''
            return str(row[idx]).strip() if row[idx] else ''

        date_str = get('date')
        if not re.search(r'\d{1,2}\s+\w{3}\s+\d{4}|\d{1,2}[/-]\d{1,2}[/-]\d{4}', date_str):
            continue
        if 'opening balance' in get('desc').lower():
            continue

        records.append({
            'raw_date':    date_str,
            'description': get('desc'),
            'ref_no':      get('ref'),
            'withdrawal':  get('withdrawal'),
            'deposit':     get('deposit'),
            'balance':     get('balance'),
        })

    return pd.DataFrame(records) if records else pd.DataFrame()


# ── Excel Parser ────────────────────────────────────────────────────────────

def _load_from_excel(file_bytes: bytes, filename: str) -> Tuple[pd.DataFrame, List[str]]:
    messages = []
    try:
        xl = pd.ExcelFile(io.BytesIO(file_bytes))
        for sheet in xl.sheet_names:
            df_raw = pd.read_excel(io.BytesIO(file_bytes), sheet_name=sheet, header=None)
            result = _detect_and_parse_excel(df_raw)
            if result is not None and not result.empty:
                messages.append(f"Loaded from sheet: {sheet}")
                return result, messages
        messages.append("Could not detect bank statement format in Excel file")
        return pd.DataFrame(), messages
    except Exception as e:
        messages.append(f"Excel parse error: {e}")
        return pd.DataFrame(), messages


def _detect_and_parse_excel(df_raw: pd.DataFrame) -> Optional[pd.DataFrame]:
    date_kw   = ['date', 'txn date', 'value date', 'transaction date']
    desc_kw   = ['description', 'narration', 'particulars', 'details', 'remarks']
    ref_kw    = ['ref', 'chq', 'cheque', 'reference', 'utr']
    debit_kw  = ['withdrawal', 'debit', 'dr amount', 'debit amount']
    credit_kw = ['deposit', 'credit', 'cr amount', 'credit amount']
    amt_kw    = ['amount', 'amt']
    drcr_kw   = ['dr / cr', 'dr/cr', 'cr/dr']
    bal_kw    = ['balance', 'closing balance', 'closing']

    header_row = None
    fallback_row = None

    for i, row in df_raw.iterrows():
        row_lower = [str(v).lower().strip() for v in row if pd.notna(v)]
        row_str = ' '.join(row_lower)

        has_date   = any(k in row_str for k in date_kw)
        has_amount = any(k in row_str for k in (debit_kw + credit_kw + amt_kw))

        # ✅ Best case → correct header
        if has_date and has_amount:
            header_row = i
            break

        # ✅ Store fallback but DO NOT overwrite later
        if has_date and fallback_row is None:
            fallback_row = i

    # ✅ Final fallback
    if header_row is None:
        header_row = fallback_row

    if header_row is None:
        logger.warning("[BANK LOADER] No header row detected")
        return None

    df = df_raw.iloc[header_row + 1:].copy()
    raw_headers = [str(v).lower().strip() for v in df_raw.iloc[header_row]]
    df.columns  = raw_headers
    df = df.dropna(how='all')

    # ✅ ADD HERE
    logger.info(f"[BANK LOADER] Header row: {header_row}")
    logger.info(f"[BANK LOADER] Raw headers: {raw_headers}")

    col_map  = {}
    drcr_col = None
    amt_col  = None

    for col in df.columns:
        col_l = col.lower()
        if (any(k in col_l for k in date_kw) or 'dt' in col_l) and 'raw_date' not in col_map.values():
            col_map[col] = 'raw_date'
        elif any(k in col_l for k in desc_kw) and 'description' not in col_map.values():
            col_map[col] = 'description'
        elif any(k in col_l for k in ref_kw) and 'ref_no' not in col_map.values():
            col_map[col] = 'ref_no'
        elif any(k in col_l for k in debit_kw):
            col_map[col] = 'withdrawal'
        elif any(k in col_l for k in credit_kw):
            col_map[col] = 'deposit'
        elif any(k in col_l for k in bal_kw) and 'balance' not in col_map.values():
            col_map[col] = 'balance'
        elif any(k in col_l for k in drcr_kw) and drcr_col is None:
            drcr_col = col
        elif any(k in col_l for k in amt_kw) and amt_col is None:
            amt_col = col

    if 'raw_date' not in col_map.values():
        logger.warning(f"[BANK LOADER] Date column not detected. Columns: {list(df.columns)}")
        return None

    df = df.rename(columns=col_map)

    # Handle single Amount + Dr/Cr direction column (Kotak statement format)
    # Kotak CSV has duplicate "Dr / Cr" column names — use positional indexing
    if amt_col and 'withdrawal' not in df.columns and 'deposit' not in df.columns:
        # Find amount column positionally in the renamed df
        cols_list = list(df.columns)
        amt_idx  = next((i for i, c in enumerate(cols_list) if any(k in str(c).lower().strip() for k in amt_kw)), None)
        drcr_idx = next((i for i, c in enumerate(cols_list) if any(k in str(c).lower().strip() for k in drcr_kw)), None)
        if amt_idx is not None and drcr_idx is not None:
            amt_series  = df.iloc[:, amt_idx].apply(_parse_amount)
            drcr_series = df.iloc[:, drcr_idx].astype(str).str.strip().str.upper()
            df.insert(len(df.columns), '_amount', amt_series)
            df.insert(len(df.columns), '_drcr',   drcr_series)
            df['withdrawal'] = df['_amount'].where(df['_drcr'] == 'DR', 0.0)
            df['deposit']    = df['_amount'].where(df['_drcr'] == 'CR', 0.0)
            df = df.drop(columns=['_amount', '_drcr'], errors='ignore')

    keep = [c for c in ['raw_date','description','ref_no','withdrawal','deposit','balance']
            if c in df.columns]
    return df[keep].copy()



def _load_from_csv(file_bytes: bytes, filename: str) -> Tuple[pd.DataFrame, List[str]]:
    """
    Load bank statement CSV with variable column widths (e.g. Kotak statement export).
    Forces 10 columns so the C parser doesn't crash on rows with differing field counts.
    """
    messages = []
    try:
        # Force 10 named columns — handles Kotak's mixed-width header block
        df_raw = pd.read_csv(
            io.BytesIO(file_bytes),
            header=None,
            encoding='utf-8-sig',
            names=range(10),
        )
        result = _detect_and_parse_excel(df_raw)
        if result is None:
            messages.append("Could not detect bank statement format in CSV")
            return pd.DataFrame(), messages
        messages.append(f"Parsed {len(result)} rows from CSV")
        return result, messages
    except Exception as e:
        messages.append(f"CSV parse error: {e}")
        return pd.DataFrame(), messages


# ── Normalizer ──────────────────────────────────────────────────────────────

def _normalize(df: pd.DataFrame) -> pd.DataFrame:
    df = df.copy()
    if 'raw_date' in df.columns:
        df['date'] = pd.to_datetime(df['raw_date'], dayfirst=True, errors='coerce')

        if df['date'].isna().mean() > 0.5:
            logger.warning("[BANK LOADER] Switching to dayfirst=False due to high NaT")
            df['date'] = pd.to_datetime(df['raw_date'], dayfirst=False, errors='coerce')

        # Final fallback for text dates like 01-Apr-2025
        before_na = df['date'].isna().sum()

        df['date'] = df['date'].fillna(
            pd.to_datetime(df['raw_date'], format='%d-%b-%Y', errors='coerce')
        )

        after_na = df['date'].isna().sum()

        if after_na < before_na:
            logger.info("[BANK LOADER] Applied text date fallback (%d-%b-%Y)")

        df['date'] = df['date'].fillna(
            pd.to_datetime(df['raw_date'], errors='coerce')
        )

        df = df.drop(columns=['raw_date'])
    elif 'date' in df.columns:
        df['date'] = pd.to_datetime(df['date'], dayfirst=True, errors='coerce')

    df = df.dropna(subset=['date'])

    if df.empty:
        logger.warning("[BANK LOADER] All rows dropped due to invalid date parsing")

    for col in ['withdrawal', 'deposit', 'balance']:
        if col in df.columns:
            df[col] = df[col].apply(_parse_amount)
        else:
            df[col] = 0.0

    if 'description' not in df.columns:
        df['description'] = ''
    df['description'] = df['description'].fillna('').astype(str).str.strip()
    if 'ref_no' not in df.columns:
        df['ref_no'] = ''
    df['ref_no'] = df['ref_no'].fillna('').astype(str).str.strip()

    df['source'] = 'bank'
    return df.reset_index(drop=True)


def _parse_amount(val) -> float:
    if pd.isna(val) or val == '' or val is None:
        return 0.0
    try:
        return float(str(val).replace(',', '').replace(' ', '').replace('−', '-'))
    except:
        return 0.0
