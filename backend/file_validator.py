"""
file_validator.py
─────────────────────────────────────────────────────────────────────────────
Lightweight file fingerprinting for FinRecon's three reconciliation modules.

Purpose
───────
Before any heavy parsing happens, validate that each uploaded file actually
belongs to the module it was sent to.  Returns a clear, user-facing error
message when the wrong file is uploaded (e.g. a bank statement dropped into
the GST purchase register slot).

Usage
─────
    from file_validator import validate_file

    ok, detected, reason = validate_file(file_bytes, filename, expected='gst_books')
    if not ok:
        raise HTTPException(status_code=422, detail=reason)

`expected` values
─────────────────
    'gst_books'     — GST module, purchase register / books file
    'gst_ims'       — GST module, IMS / GSTR-2B portal file
    'bank_stmt'     — Bank module, bank statement (PDF / Excel / CSV)
    'bank_erp'      — Bank module, ERP account ledger
    'payment_erp'   — Payment module, ERP payments / invoice file
    'payment_gw'    — Payment module, payment gateway file

Design
──────
Validation is intentionally LENIENT — it only rejects files that are clearly
wrong (e.g. a bank statement has zero invoice columns).  It never blocks a
file just because it's from an unfamiliar ERP format; the actual parsers
handle format variations.  The goal is to catch user mistakes, not to be a
strict schema validator.
"""

import io
import re
import logging
import pandas as pd
from pathlib import Path
from typing import Tuple, List, Optional

logger = logging.getLogger(__name__)


# ── Friendly module names for error messages ──────────────────────────────
_MODULE_LABELS = {
    'gst_books':    'GST Purchase Register (Books)',
    'gst_ims':      'GST IMS / GSTR-2B file',
    'bank_stmt':    'Bank Statement',
    'bank_erp':     'ERP Account Ledger',
    'payment_erp':  'ERP Payments / Invoice file (Zoho Books export)',
    'payment_gw':   'Payment Gateway file (PhonePe / Cashfree / Stripe / Zoho Payments)',
}

# ── Signal column sets per expected file type ─────────────────────────────
# Each tuple: (signal_keywords, min_matches_required, label_if_detected_here)
# Keywords are checked as substrings against lowercased column names / cell values.

_SIGNALS = {
    # ── GST module ────────────────────────────────────────────────────────

    # Purchase Register: invoice numbers + GST tax columns
    'gst_books': [
        ('invoice', 1),   # invoice_no, invoice_number, bill_no, etc.
        ('gstin',   0),   # GSTIN column (optional — non-GST vendors may lack it)
        ('cgst',    0),   # CGST / SGST / IGST (at least one GST component)
        ('sgst',    0),
        ('igst',    0),
        ('taxable', 0),   # taxable_value, taxable_amount
    ],

    # IMS / GSTR-2B: GSTIN header + supplier GSTIN in data
    'gst_ims': [
        ('gstin',       1),
        ('gstr',        0),   # GSTR-2B, GSTR-2A in filename or cell
        ('ims',         0),
        ('itc',         0),   # ITC eligible / ITC amount
        ('supplier',    0),
        ('trade_name',  0),
    ],

    # ── Bank module ───────────────────────────────────────────────────────

    # Bank Statement: withdrawal / deposit / balance pattern
    'bank_stmt': [
        ('balance',    1),
        ('withdrawal', 0),
        ('deposit',    0),
        ('debit',      0),
        ('credit',     0),
        ('amount',     0),
        ('narration',  0),
        ('utr',        0),
        ('chq',        0),
        ('ifsc',       0),
        ('account',    0),
    ],

    # ERP Ledger: double-entry debit/credit ledger
    # LENIENT — only 1 required signal so Zoho Books exports with
    # "Debit Amount" / "Credit Amount" or Dr/Cr columns still pass.
    'bank_erp': [
        ('debit',       1),   # required — covers "debit", "debit amount", "dr amount"
        ('credit',      0),   # optional — sometimes only one side column exists
        ('dr',          0),   # Dr/Cr column names (Zoho Books)
        ('cr',          0),
        ('transaction', 0),
        ('voucher',     0),
        ('vch',         0),
        ('ledger',      0),
        ('journal',     0),
        ('amount',      0),   # generic amount col
        ('narration',   0),
        ('particulars', 0),
    ],

    # ── Payment module ────────────────────────────────────────────────────

    # ERP Payments / Invoices: Zoho Books exports
    'payment_erp': [
        ('payment_id',  0),
        ('invoice_id',  0),
        ('invoice_no',  0),
        ('invoice_number', 0),
        ('customer',    1),
        ('bcy',         0),   # BCY amount — Zoho Books specific
        ('exchange_rate', 0),
    ],

    # Gateway files: platform-specific columns
    'payment_gw': [
        ('phonepe',     0),
        ('cashfree',    0),
        ('stripe',      0),
        ('razorpay',    0),
        ('paytm',       0),
        ('upi',         0),
        ('gateway',     0),
        ('settlement',  0),
        ('transaction_id', 0),
        ('merchant',    0),
        ('captured',    0),   # Stripe
        ('refund',      0),
    ],
}

# ── Cross-module detection: what does a file look like? ──────────────────
# Used to give the user a "this looks like a X file" hint in the error message.
_DETECTORS = [
    # (label, required_keywords_any_of, min_score)
    ('Bank Statement',            ['balance', 'withdrawal', 'deposit', 'utr', 'chq', 'ifsc'],        2),
    ('ERP Account Ledger',        ['debit', 'credit', 'dr', 'cr', 'voucher', 'vch', 'ledger', 'journal', 'narration', 'particulars'],  2),
    ('GST Purchase Register',     ['invoice', 'gstin', 'cgst', 'sgst', 'igst', 'taxable'],           2),
    ('GST IMS / GSTR-2B',         ['gstin', 'gstr', 'ims', 'itc', 'supplier', 'trade_name'],         2),
    ('Payment Gateway File',      ['upi', 'gateway', 'settlement', 'stripe', 'cashfree', 'phonepe',
                                   'transaction_id', 'merchant', 'captured'],                          2),
    ('ERP Payments / Invoices',   ['payment_id', 'invoice_id', 'customer', 'bcy', 'invoice_number'], 2),
]


# ══════════════════════════════════════════════════════════════════════════
# PUBLIC API
# ══════════════════════════════════════════════════════════════════════════
def validate_file(file_bytes: bytes, filename: str, expected: str) -> Tuple[bool, str, str]:
    """
    Validate that `file_bytes` is appropriate for the `expected` slot.

    Returns
    ───────
    (is_valid, detected_as, reason)

    is_valid    — True if file passes, False if wrong file uploaded
    detected_as — Short label of what the file actually looks like
                  e.g. 'Bank Statement', 'GST Purchase Register'
    reason      — Human-readable explanation (shown to user on failure)
                  Empty string if is_valid is True.
    """
    ext = Path(filename).suffix.lower()

    # ── PDF: only allowed for bank_stmt ───────────────────────────────────
    if ext == '.pdf':
        if expected == 'bank_stmt':
            return True, 'Bank Statement (PDF)', ''
        label = _MODULE_LABELS.get(expected, expected)
        return (
            False,
            'PDF file',
            f"PDF files are only supported for Bank Statements. "
            f"The '{label}' slot requires an Excel or CSV file."
        )

    # ── Must be Excel or CSV from here ────────────────────────────────────
    if ext not in ('.xlsx', '.xls', '.csv'):
        label = _MODULE_LABELS.get(expected, expected)
        return (
            False,
            f'Unsupported file ({ext})',
            f"Unsupported file type '{ext}'. Please upload an Excel (.xlsx / .xls) "
            f"or CSV (.csv) file for the '{label}' slot."
        )

    # ── Extract text fingerprint from file ────────────────────────────────
    fingerprint = _extract_fingerprint(file_bytes, ext)
    if not fingerprint:
        # Can't read the file at all
        return (
            False,
            'Unreadable file',
            f"Could not read '{filename}'. The file may be corrupted, "
            f"password-protected, or in an unsupported format."
        )
    # ── Score against expected type ───────────────────────────────────────    
    # ✅ NOW define first
    expected_score = _score(fingerprint, expected)
    detected_as    = _detect_what_it_is(fingerprint)

    # ✅ THEN log
    logger.info(f"[VALIDATOR] Expected: {expected}")
    logger.info(f"[VALIDATOR] Detected: {detected_as}")
    logger.info(f"[VALIDATOR] Score: {expected_score}")


    # ── Decision logic ────────────────────────────────────────────────────
    expected_label = _MODULE_LABELS.get(expected, expected)

    # Case 1: File clearly matches what we expect — pass
    if expected_score >= _min_score_to_pass(expected):
        return True, detected_as, ''

    # Case 2: File has almost no recognisable financial columns at all
    #         (e.g. someone uploaded a random HR sheet or blank file)
    total_financial_signals = sum(
        _score(fingerprint, t) for t in _SIGNALS
    )
    if total_financial_signals == 0:
        return (
            False,
            'Non-financial file',
            f"'{filename}' does not appear to be a financial data file. "
            f"Please upload a valid {expected_label}."
        )

    # Case 3: File matches a DIFFERENT module's file type — most helpful case
    if detected_as and detected_as != _MODULE_LABELS.get(expected, ''):
        hint = _slot_hint(expected)
        return (
            False,
            detected_as,
            f"Wrong file uploaded. '{filename}' looks like a {detected_as}, "
            f"but this slot expects a {expected_label}. {hint}"
        )

    # Case 4: File has financial data but missing required columns for this slot
    missing = _what_is_missing(fingerprint, expected)
    if missing:
        return (
            False,
            detected_as or 'Unknown financial file',
            f"'{filename}' may be a {expected_label} but is missing required "
            f"columns: {missing}. Please check the file and try again."
        )

    # Default: pass with a warning (lenient — let the parser try)
    return True, detected_as or 'Financial file', ''


def validate_bank_pair(
    bank_bytes: bytes, bank_filename: str,
    erp_bytes:  bytes, erp_filename:  str,
) -> List[str]:
    """
    Validate both files for the Bank module together.
    Returns a list of error strings (empty = all good).

    Also detects the common mistake of uploading them in the wrong slots
    (bank statement in the ERP slot and vice versa).
    """
    errors = []

    ok_bank, det_bank, err_bank = validate_file(bank_bytes, bank_filename, 'bank_stmt')
    ok_erp,  det_erp,  err_erp  = validate_file(erp_bytes,  erp_filename,  'bank_erp')

    # Both wrong in their own slots — check if they're swapped
    if not ok_bank and not ok_erp:
        bank_fp = _extract_fingerprint(bank_bytes, Path(bank_filename).suffix.lower())
        erp_fp  = _extract_fingerprint(erp_bytes,  Path(erp_filename).suffix.lower())
        bank_as_erp  = _score(bank_fp, 'bank_erp')  if bank_fp else 0
        erp_as_bank  = _score(erp_fp,  'bank_stmt') if erp_fp  else 0
        if bank_as_erp >= _min_score_to_pass('bank_erp') and \
           erp_as_bank  >= _min_score_to_pass('bank_stmt'):
            errors.append(
                "Files appear to be swapped. "
                f"'{bank_filename}' looks like an ERP ledger and "
                f"'{erp_filename}' looks like a bank statement. "
                "Please upload them in the correct slots."
            )
            return errors

    if not ok_bank:
        errors.append(f"Bank Statement slot: {err_bank}")
    if not ok_erp:
        errors.append(f"ERP Ledger slot: {err_erp}")
    return errors


# ══════════════════════════════════════════════════════════════════════════
# INTERNALS
# ══════════════════════════════════════════════════════════════════════════

def _extract_fingerprint(file_bytes: bytes, ext: str) -> Optional[str]:
    """
    Extract a single lowercase string containing all text visible in the
    first 30 rows / first sheet of the file.  Used for keyword matching.
    """
    try:
        if ext in ('.xlsx', '.xls'):
            xl  = pd.ExcelFile(io.BytesIO(file_bytes))
            df  = pd.read_excel(io.BytesIO(file_bytes),
                                sheet_name=xl.sheet_names[0],
                                header=None, nrows=30)
            # Also include sheet names
            extra = ' '.join(xl.sheet_names)
        elif ext == '.csv':
            # Decode first 4 KB — enough for column headers
            raw = None
            for enc in ('utf-8-sig', 'utf-8', 'cp1252', 'latin-1'):
                try:
                    raw = file_bytes[:4096].decode(enc)
                    break
                except Exception:
                    continue
            if not raw:
                return None
            df    = pd.read_csv(io.StringIO(raw), header=None,
                                nrows=30, on_bad_lines='skip')
            extra = raw[:500]
        else:
            return None

        cells = []
        for _, row in df.iterrows():
            for v in row:
                if pd.notna(v):
                    cells.append(str(v).lower().strip())
        fingerprint = ' '.join(cells)
        if ext in ('.xlsx', '.xls'):
            fingerprint += ' ' + extra.lower()
        return fingerprint

    except Exception as e:
        logger.debug(f"Fingerprint extraction failed: {e}")
        return None


def _score(fingerprint: str, file_type: str) -> int:
    """Count how many signal keywords for `file_type` appear in the fingerprint."""
    if not fingerprint or file_type not in _SIGNALS:
        return 0
    return sum(
        1 for kw, _ in _SIGNALS[file_type]
        if kw.replace('_', ' ') in fingerprint or kw in fingerprint
    )


def _min_score_to_pass(file_type: str) -> int:
    """Minimum signal matches required to consider a file valid for this slot."""

    # 🔥 FIX: Bank statement should be VERY lenient
    if file_type == 'bank_stmt':
        return 1   # only balance is enough

    # ERP already lenient
    if file_type == 'bank_erp':
        return 1

    required = sum(1 for _, min_m in _SIGNALS.get(file_type, []) if min_m >= 1)

    return max(required, 2)


def _detect_what_it_is(fingerprint: str) -> str:
    """Return the best-guess label of what this file actually is."""
    if not fingerprint:
        return ''
    best_label, best_score = '', 0
    for label, keywords, min_score in _DETECTORS:
        score = sum(1 for kw in keywords if kw in fingerprint)
        if score >= min_score and score > best_score:
            best_score = score
            best_label = label
    return best_label


def _what_is_missing(fingerprint: str, file_type: str) -> str:
    """Return a string describing required columns that are absent."""
    missing = []
    for kw, min_m in _SIGNALS.get(file_type, []):
        if min_m >= 1 and kw not in fingerprint:
            missing.append(f"'{kw}'")
    return ', '.join(missing)


def _slot_hint(expected: str) -> str:
    """Return a helpful tip for what to upload in this slot."""
    hints = {
        'gst_books':   "Upload your Purchase Register exported from Zoho Books, Tally, Busy, or any ERP with invoice and GST columns.",
        'gst_ims':     "Upload the IMS data downloaded from the GST portal (JSON or Excel), or your GSTR-2B file.",
        'bank_stmt':   "Upload your bank account statement (PDF, Excel or CSV) downloaded from your bank's internet banking portal.",
        'bank_erp':    "Upload the account ledger for your bank account exported from your ERP (Zoho Books, Tally, Busy, etc.).",
        'payment_erp': "Upload the Payments Received or Invoice Details report exported from Zoho Books.",
        'payment_gw':  "Upload the transaction report downloaded from your payment gateway (PhonePe, Cashfree, Stripe, or Zoho Payments).",
    }
    return hints.get(expected, '')
