"""Payment Reconciliation — Auto-detecting File Loader"""
import pandas as pd
import io
import logging
from typing import Tuple, Optional

logger = logging.getLogger(__name__)


def detect_file_type(file_bytes: bytes, filename: str) -> str:
    fname = filename.lower()
    if fname.endswith('.pdf'):
        return 'bank'
    try:
        if fname.endswith('.csv'):
            df = pd.read_csv(io.BytesIO(file_bytes), nrows=2)
            cols = set(str(c).lower().strip() for c in df.columns)
        else:
            raw = pd.read_excel(io.BytesIO(file_bytes), header=None, nrows=3)
            def _is_header_row(row):
                vals = [str(v).lower().strip() for v in (row.tolist() if hasattr(row,'tolist') else row) if str(v) not in ('nan','')]
                # A header row has mostly text-like values, not numbers/dates
                text_vals = [v for v in vals if not v.replace('.','').replace('-','').replace(':','').isdigit()]
                return len(text_vals) > len(vals) * 0.7 and len(vals) > 2
            row0 = raw.iloc[0].tolist()
            row1 = raw.iloc[1].tolist()
            if _is_header_row(row0):
                cols = set(str(v).lower().strip() for v in row0 if str(v) not in ('nan',''))
            else:
                cols = set(str(v).lower().strip() for v in row1 if str(v) not in ('nan',''))

        if 'payment_id' in cols and 'payment_number' in cols:
            return 'payments_received'
        # Zoho Books "Payments Received" export: has 'paymentid' + 'deposit to'
        if 'paymentid' in cols and ('deposit to' in cols or 'invoice#' in cols or 'amount (bcy)' in cols):
            return 'payments_received'
        if 'invoice_id' in cols and 'invoice_number' in cols:
            return 'invoice_details'
        # Zoho Books "Receivable Details" export
        if 'transaction_id' in cols and 'transaction_type' in cols and 'item_id' in cols:
            return 'receivable_details'
        if any('phonepe' in c for c in cols):
            return 'phonepe'
        if any('cashfree' in c for c in cols):
            return 'cashfree'
        # Stripe Balance Summary (category/net_amount) — informational only, not transactions
        if 'category' in cols and 'net_amount' in cols and 'captured' not in cols:
            return 'stripe_balance_summary'
        if 'converted amount' in cols or ('id' in cols and 'captured' in cols):
            return 'stripe'
        if 'transactionid' in cols or 'transactiontype' in cols:
            return 'zoho_payments'
        # ── Razorpay: id+method+entity columns ───────────────────────────
        if ('method' in cols and 'entity' in cols) or any('razorpay' in c for c in cols):
            return 'razorpay'
        # ── PayU: 'mihpayid' is the canonical PayU transaction ID field ──
        if any('mihpayid' in c or 'pg_type' in c for c in cols):
            return 'payu'
        # ── Tally payments/sales register ──────────────────────────────────
        cols_str = ' '.join(cols)
        if ('vch type' in cols_str or 'vouchertype' in cols_str) and any(k in cols_str for k in ['party name', 'ledger name']):
            return 'tally_payments'
        # ── Busy payments/sales register ───────────────────────────────────
        if 'voucher type' in cols_str and 'party name' in cols_str:
            return 'busy_payments'
        if any(k in ' '.join(cols) for k in ['deposit', 'withdrawal', 'balance']):
            return 'bank'
    except Exception as e:
        logger.warning(f"Detection error for {filename}: {e}")
    return 'unknown'


def load_payments_received(file_bytes: bytes) -> Tuple[pd.DataFrame, Optional[str]]:
    raw = pd.read_excel(io.BytesIO(file_bytes), header=None)
    company = None
    try:
        val = str(raw.iloc[0, 0]).split('\n')[0].strip()
        if val.lower() not in ('nan', 'none', ''):
            company = val
    except:
        pass
    header_row = 1
    for i, row in raw.iterrows():
        if 'payment_id' in [str(v).lower().strip() for v in row.tolist()]:
            header_row = i
            break
    df = pd.read_excel(io.BytesIO(file_bytes), header=header_row)
    df.columns = [str(c).strip().lower() for c in df.columns]

    def _col(*candidates):
        for c in candidates:
            if c in df.columns:
                return df[c]
        return pd.Series('', index=df.index)

    # Amount: standard export uses 'bcy_amount'; gateway_ID export uses 'amount (bcy)'
    df['amount']     = pd.to_numeric(
        _col('bcy_amount', 'amount (bcy)', 'amount'), errors='coerce').fillna(0)
    df['date']       = pd.to_datetime(_col('date'), errors='coerce')
    # Gateway/account: standard = 'account_name'; gateway_ID = 'deposit to'
    df['gateway']    = _col('account_name', 'deposit to').fillna('').astype(str)
    # Payment ID: standard = 'customer_payment.cf.paymentid'; gateway_ID = 'paymentid'
    df['pay_id']     = _col('customer_payment.cf.paymentid', 'paymentid').fillna('').astype(str)
    # Invoice number: standard = 'invoice_number'; gateway_ID = 'invoice#'
    df['invoice_no'] = _col('invoice_number', 'invoice#').fillna('').astype(str)
    df['customer']   = _col('customer_name').fillna('').astype(str)
    # Currency: standard = 'currency_code'; gateway_ID = 'currency'
    df['currency']   = _col('currency_code', 'currency').fillna('INR').astype(str)
    df['status']     = _col('paymentstatus').fillna('').astype(str)
    # Payment mode: standard = 'payment_mode'; gateway_ID = 'payment mode'
    df['pay_mode']   = _col('payment_mode', 'payment mode').fillna('').astype(str)
    logger.info(f"Payments Received: {len(df)} records, company: {company}")
    return df, company


def load_invoice_details(file_bytes: bytes) -> pd.DataFrame:
    raw = pd.read_excel(io.BytesIO(file_bytes), header=None)
    header_row = 1
    for i, row in raw.iterrows():
        if 'invoice_id' in [str(v).lower().strip() for v in row.tolist()]:
            header_row = i
            break
    df = pd.read_excel(io.BytesIO(file_bytes), header=header_row)
    df.columns = [str(c).strip().lower() for c in df.columns]
    df['invoice_no']    = df.get('invoice_number', '').fillna('').astype(str)
    df['customer']      = df.get('customer_name', '').fillna('').astype(str)
    df['date']          = pd.to_datetime(df.get('date', pd.NaT), errors='coerce')
    df['status']        = df.get('status', '').fillna('').astype(str)
    df['currency']      = df.get('currency_code', 'INR').fillna('INR').astype(str)
    df['bcy_total']     = pd.to_numeric(df.get('bcy_total', 0), errors='coerce').fillna(0)
    df['fcy_total']     = pd.to_numeric(df.get('fcy_total', 0), errors='coerce').fillna(0)
    df['exchange_rate'] = pd.to_numeric(df.get('exchange_rate', 1), errors='coerce').fillna(1)
    df['sgst']          = pd.to_numeric(df.get('sgst', 0), errors='coerce').fillna(0)
    df['cgst']          = pd.to_numeric(df.get('cgst', 0), errors='coerce').fillna(0)
    df['igst']          = pd.to_numeric(df.get('igst', 0), errors='coerce').fillna(0)
    df['taxable_value'] = pd.to_numeric(df.get('amount_without_tax', 0), errors='coerce').fillna(0)
    df['discount']      = pd.to_numeric(df.get('discount_amount', 0), errors='coerce').fillna(0)
    df['gst_treatment'] = df.get('gst_treatment', '').fillna('').astype(str)
    df['gst_no']        = df.get('gst_no', '').fillna('').astype(str)
    df['pay_id']        = df.get('invoice.cf.paymentid', '').fillna('').astype(str)
    logger.info(f"Invoice Details: {len(df)} records")
    return df


def load_phonepe(file_bytes: bytes) -> pd.DataFrame:
    df = pd.read_csv(io.BytesIO(file_bytes))
    df.columns = [str(c).strip() for c in df.columns]
    df['amount']  = pd.to_numeric(df.get('Transaction Amount', pd.Series(dtype=float)), errors='coerce').fillna(0)
    df['date']    = pd.to_datetime(df.get('Transaction Date', pd.NaT), errors='coerce', dayfirst=True)
    df['pay_id']  = df.get('Merchant Order Id', '').fillna('').astype(str)
    df['ref_id']  = df.get('PhonePe Reference Id', '').fillna('').astype(str)
    df['status']  = df.get('Transaction Status', '').fillna('').astype(str)
    df['upi']     = pd.to_numeric(df.get('UPI Amount', 0), errors='coerce').fillna(0)
    df['cc']      = pd.to_numeric(df.get('Credit card Amount', 0), errors='coerce').fillna(0)
    df['dc']      = pd.to_numeric(df.get('Debit card Amount', 0), errors='coerce').fillna(0)
    df['gateway'] = 'PhonePe'
    logger.info(f"PhonePe: {len(df)} records")
    return df


def load_cashfree(file_bytes: bytes) -> pd.DataFrame:
    df = pd.read_csv(io.BytesIO(file_bytes))
    df.columns = [str(c).strip() for c in df.columns]
    df['amount']   = pd.to_numeric(df.get('Transaction Amount', 0), errors='coerce').fillna(0)
    df['date']     = pd.to_datetime(df.get('Transaction Time', pd.NaT), errors='coerce')
    df['pay_id']   = df.get('Customer Reference ID', '').fillna('').astype(str)
    df['order_id'] = df.get('Order Id', '').fillna('').astype(str)
    df['status']   = df.get('Transaction Status', '').fillna('').astype(str)
    df['mode']     = df.get('Payment Mode', '').fillna('').astype(str)
    df['gateway']  = 'Cashfree'
    logger.info(f"Cashfree: {len(df)} records")
    return df


def load_stripe(file_bytes: bytes) -> pd.DataFrame:
    df = pd.read_csv(io.BytesIO(file_bytes))
    df.columns = [str(c).strip() for c in df.columns]
    df['amount_fc']  = pd.to_numeric(df.get('Amount', 0), errors='coerce').fillna(0)
    df['amount_inr'] = pd.to_numeric(df.get('Converted Amount', 0), errors='coerce').fillna(0)
    df['refund_inr'] = pd.to_numeric(df.get('Converted Amount Refunded', 0), errors='coerce').fillna(0)
    df['fee']        = pd.to_numeric(df.get('Fee', 0), errors='coerce').fillna(0)
    df['tax_on_fee'] = pd.to_numeric(df.get('Taxes On Fee', 0), errors='coerce').fillna(0)
    df['date']       = pd.to_datetime(df.get('Created date (UTC)', pd.NaT), errors='coerce', dayfirst=True)
    df['charge_id']  = df.get('id', '').fillna('').astype(str)
    df['currency']   = df.get('Currency', '').fillna('').astype(str).str.upper()
    df['status']     = df.get('Status', '').fillna('').astype(str)
    df['gateway']    = 'Stripe'
    logger.info(f"Stripe: {len(df)} records")
    return df


def load_zoho_payments(file_bytes: bytes, filename: str) -> pd.DataFrame:
    df = pd.read_csv(io.BytesIO(file_bytes)) if filename.lower().endswith('.csv') \
         else pd.read_excel(io.BytesIO(file_bytes), header=0)
    df.columns = [str(c).strip() for c in df.columns]
    df['amount']   = pd.to_numeric(df.get('Amount', 0), errors='coerce').fillna(0)
    df['net']      = pd.to_numeric(df.get('NetAmount', 0), errors='coerce').fillna(0)
    df['fee']      = pd.to_numeric(df.get('Fee', 0), errors='coerce').fillna(0)
    df['date']     = pd.to_datetime(df.get('TransactionDate', pd.NaT), errors='coerce')
    df['txn_id']   = df.get('TransactionID', '').fillna('').astype(str)
    df['type']     = df.get('TransactionType', '').fillna('').astype(str)
    df['status']   = df.get('Status', '').fillna('').astype(str)
    df['mode']     = df.get('PaymentMethod', '').fillna('').astype(str)
    df['customer'] = df.get('CustomerName', '').fillna('').astype(str)
    df['gateway']  = 'Zoho Payments'
    logger.info(f"Zoho Payments: {len(df)} records")
    return df


def load_bank(file_bytes: bytes, filename: str) -> pd.DataFrame:
    try:
        from bank_statement_loader import load_bank_statement_from_bytes
        result = load_bank_statement_from_bytes(file_bytes, filename)
        df = result[0] if isinstance(result, tuple) else result
        logger.info(f"Bank: {len(df)} transactions")
        return df
    except Exception as e:
        logger.error(f"Bank load error: {e}")
        return pd.DataFrame()



def load_razorpay(file_bytes: bytes, filename: str) -> pd.DataFrame:
    """
    Razorpay transaction/payment report.
    Supports both the standard CSV export and the settlement report.

    Razorpay CSV columns (payments report):
        id, entity, amount, currency, status, order_id, created_at,
        email, contact, method, description

    Razorpay settlement report columns:
        settlement_id, type, amount, fee, tax, created_at, description
    """
    ext = filename.lower()
    try:
        if ext.endswith('.csv'):
            df = pd.read_csv(io.BytesIO(file_bytes), encoding='utf-8-sig')
        else:
            df = pd.read_excel(io.BytesIO(file_bytes), header=0)
    except Exception as e:
        logger.error(f"Razorpay load error: {e}")
        return pd.DataFrame()

    df.columns = [str(c).strip() for c in df.columns]
    cols_l = {c.lower(): c for c in df.columns}

    # ── Detect settlement vs payments report ──────────────────────────────
    is_settlement = any('settlement' in c for c in cols_l)

    def _get(col_lower, default=''):
        orig = cols_l.get(col_lower)
        return df[orig] if orig else pd.Series(default, index=df.index)

    if is_settlement:
        # Settlement report: amount already in INR paise → convert to rupees
        raw_amt = pd.to_numeric(_get('amount', 0), errors='coerce').fillna(0)
        # Razorpay amounts in paise — divide by 100
        df['amount']   = (raw_amt / 100).round(2)
        df['date']     = pd.to_datetime(_get('created_at', pd.NaT), errors='coerce')
        df['pay_id']   = _get('settlement_id', '').astype(str)
        df['ref_id']   = _get('utr', '').astype(str)
        df['status']   = _get('type', '').astype(str)          # 'settlement', 'refund'
        df['mode']     = _get('payment_method', '').astype(str)
        df['fee']      = (pd.to_numeric(_get('fee', 0), errors='coerce').fillna(0) / 100).round(2)
        df['tax']      = (pd.to_numeric(_get('tax', 0), errors='coerce').fillna(0) / 100).round(2)
        df['customer'] = _get('email', '').astype(str)
        df['order_id'] = _get('order_id', '').astype(str)
    else:
        # Standard payments report
        raw_amt = pd.to_numeric(_get('amount', 0), errors='coerce').fillna(0)
        # Amounts in paise
        df['amount']   = (raw_amt / 100).round(2)
        df['date']     = pd.to_datetime(_get('created_at', pd.NaT), errors='coerce')
        df['pay_id']   = _get('id', '').astype(str)
        df['ref_id']   = _get('order_id', '').astype(str)
        df['status']   = _get('status', '').astype(str)        # 'captured', 'refunded', 'failed'
        df['mode']     = _get('method', '').astype(str)        # 'upi', 'card', 'netbanking'
        df['fee']      = (pd.to_numeric(_get('fee', 0), errors='coerce').fillna(0) / 100).round(2)
        df['tax']      = (pd.to_numeric(_get('tax', 0), errors='coerce').fillna(0) / 100).round(2)
        df['customer'] = _get('email', '').astype(str)
        df['order_id'] = _get('order_id', '').astype(str)

    df['gateway'] = 'Razorpay'
    logger.info(f"Razorpay: {len(df)} records (settlement={is_settlement})")
    return df


def load_payu(file_bytes: bytes, filename: str) -> pd.DataFrame:
    """
    PayU transaction report.
    Supports the standard CSV/Excel export from PayU merchant dashboard.

    PayU report columns:
        Mihpayid / Transaction ID, Date, Amount, Status, Mode, Email,
        Firstname, Lastname, Productinfo, Udf1..5, Bank Ref No, PG_TYPE
    """
    ext = filename.lower()
    try:
        if ext.endswith('.csv'):
            df = pd.read_csv(io.BytesIO(file_bytes), encoding='utf-8-sig')
        else:
            df = pd.read_excel(io.BytesIO(file_bytes), header=0)
    except Exception as e:
        logger.error(f"PayU load error: {e}")
        return pd.DataFrame()

    df.columns = [str(c).strip() for c in df.columns]
    cols_l = {c.lower(): c for c in df.columns}

    def _get(col_lower, default=''):
        orig = cols_l.get(col_lower)
        return df[orig] if orig else pd.Series(default, index=df.index)

    # Amount — PayU reports in rupees (not paise)
    df['amount']   = pd.to_numeric(_get('amount', 0), errors='coerce').fillna(0)
    df['date']     = pd.to_datetime(_get('date', pd.NaT), errors='coerce', dayfirst=True)
    df['pay_id']   = _get('mihpayid', _get('transaction id', '')).astype(str)
    df['ref_id']   = _get('bank ref no', _get('bank_ref_no', '')).astype(str)
    df['status']   = _get('status', '').astype(str)         # 'success', 'failure', 'pending'
    df['mode']     = _get('pg_type', _get('mode', '')).astype(str)
    df['customer'] = (_get('firstname', '') + ' ' + _get('lastname', '')).str.strip()
    df['email']    = _get('email', '').astype(str)
    df['product']  = _get('productinfo', '').astype(str)
    df['order_id'] = _get('udf1', '').astype(str)           # merchants often put order ID in UDF1

    df['gateway'] = 'PayU'
    logger.info(f"PayU: {len(df)} records")
    return df



def load_tally_payments(file_bytes: bytes, filename: str) -> Tuple[pd.DataFrame, Optional[str]]:
    """
    Tally Prime / ERP 9 — Sales Ledger or Sales Register export.
    Normalises to the same schema as load_payments_received() so
    run_reconciliation() works unchanged.

    Tally Sales Register columns (typical):
        Date | Party Name / Ledger Name | Vch Type | Vch No. | Amount | Debit | Credit

    Tally Receipts Register columns (typical):
        Date | Party Name | Vch No. | Bank | Amount | Ref/Instrument No.
    """
    ext = filename.lower()
    try:
        if ext.endswith('.csv'):
            raw_text = file_bytes.decode('utf-8-sig', errors='replace')
            lines = raw_text.splitlines()
            # Find widest row = real column header
            max_cols, header_row = 0, 0
            for i, line in enumerate(lines[:20]):
                n = len(line.split(','))
                if n > max_cols:
                    max_cols, header_row = n, i
            df = pd.read_csv(io.BytesIO(file_bytes), header=header_row,
                             encoding='utf-8-sig', on_bad_lines='skip')
        else:
            xl = pd.ExcelFile(io.BytesIO(file_bytes))
            df_raw = pd.read_excel(io.BytesIO(file_bytes),
                                   sheet_name=xl.sheet_names[0], header=None)
            # Find header row
            skip = 0
            for i, row in df_raw.iterrows():
                vals = [str(v).lower().strip() for v in row if str(v).strip() not in ('', 'nan')]
                if any(k in ' '.join(vals) for k in ['date', 'party', 'amount', 'vch']):
                    skip = i
                    break
            df = pd.read_excel(io.BytesIO(file_bytes),
                               sheet_name=xl.sheet_names[0], header=skip)
    except Exception as e:
        logger.error(f"Tally payments load error: {e}")
        return pd.DataFrame(), None

    df.columns = [str(c).lower().strip() for c in df.columns]

    # ── Extract company name from cell A1 if Excel ─────────────────────
    company = None
    try:
        if not ext.endswith('.csv'):
            cell = pd.read_excel(io.BytesIO(file_bytes), header=None, nrows=1).iloc[0, 0]
            val = str(cell).strip()
            if val and val.lower() not in ('nan', 'none', 'date'):
                company = val
    except Exception:
        pass

    def _fc(candidates):
        for c in candidates:
            if c in df.columns:
                return c
        return None

    date_col   = _fc(['date', 'voucher date', 'txn date'])
    party_col  = _fc(['party name', 'ledger name', 'name', 'party', 'customer name', 'customer'])
    amt_col    = _fc(['amount', 'net amount', 'total amount', 'credit', 'cr amount'])
    ref_col    = _fc(['vch no.', 'vch no', 'voucher no', 'voucher number', 'ref no', 'instrument no'])
    mode_col   = _fc(['payment mode', 'bank', 'mode', 'payment method'])
    inv_col    = _fc(['invoice no', 'invoice number', 'against ref', 'ref invoice'])
    status_col = _fc(['status', 'bill status'])

    if not date_col or not amt_col:
        logger.warning("Tally payments: could not find required date/amount columns")
        return pd.DataFrame(), company

    records = []
    for _, row in df.iterrows():
        date = pd.to_datetime(row.get(date_col, ''), errors='coerce') if date_col else pd.NaT
        if pd.isna(date):
            continue

        amt_raw = row.get(amt_col, 0)
        amount  = abs(float(str(amt_raw).replace(',', '').strip() or 0))
        if amount == 0:
            continue

        party    = str(row.get(party_col, '') or '').strip() if party_col else ''
        ref      = str(row.get(ref_col,   '') or '').strip() if ref_col   else ''
        mode     = str(row.get(mode_col,  '') or '').strip() if mode_col  else ''
        inv_no   = str(row.get(inv_col,   '') or '').strip() if inv_col   else ''
        status   = str(row.get(status_col,'') or '').strip() if status_col else 'paid'

        # Skip summary rows
        if any(k in party.lower() for k in ['total', 'grand total', 'subtotal', 'closing']):
            continue

        records.append({
            'amount':     amount,
            'date':       date,
            'gateway':    'Tally',
            'pay_id':     ref,
            'invoice_no': inv_no,
            'customer':   party,
            'currency':   'INR',
            'status':     status.lower() or 'paid',
            'pay_mode':   mode,
        })

    result = pd.DataFrame(records)
    logger.info(f"Tally payments: {len(result)} records, company={company}")
    return result, company


def load_busy_payments(file_bytes: bytes, filename: str) -> Tuple[pd.DataFrame, Optional[str]]:
    """
    Busy Accounting — Sales/Receipt Voucher export.
    Normalises to the same schema as load_payments_received().

    Busy Sales Register columns (typical):
        Date | Vch No. | Voucher Type | Party Name | Amount | Tax Amount | Net Amount
    """
    ext = filename.lower()
    try:
        if ext.endswith('.csv'):
            raw_text = file_bytes.decode('utf-8-sig', errors='replace')
            lines = raw_text.splitlines()
            max_cols, header_row = 0, 0
            for i, line in enumerate(lines[:20]):
                n = len(line.split(','))
                if n > max_cols:
                    max_cols, header_row = n, i
            df = pd.read_csv(io.BytesIO(file_bytes), header=header_row,
                             encoding='utf-8-sig', on_bad_lines='skip')
        else:
            xl = pd.ExcelFile(io.BytesIO(file_bytes))
            df_raw = pd.read_excel(io.BytesIO(file_bytes),
                                   sheet_name=xl.sheet_names[0], header=None)
            skip = 0
            for i, row in df_raw.iterrows():
                vals = [str(v).lower().strip() for v in row if str(v).strip() not in ('', 'nan')]
                if any(k in ' '.join(vals) for k in ['date', 'party', 'amount', 'vch']):
                    skip = i
                    break
            df = pd.read_excel(io.BytesIO(file_bytes),
                               sheet_name=xl.sheet_names[0], header=skip)
    except Exception as e:
        logger.error(f"Busy payments load error: {e}")
        return pd.DataFrame(), None

    df.columns = [str(c).lower().strip() for c in df.columns]

    company = None
    try:
        if not ext.endswith('.csv'):
            cell = pd.read_excel(io.BytesIO(file_bytes), header=None, nrows=1).iloc[0, 0]
            val = str(cell).strip()
            if val and val.lower() not in ('nan', 'none', 'date'):
                company = val
    except Exception:
        pass

    def _fc(candidates):
        for c in candidates:
            if c in df.columns:
                return c
        return None

    date_col   = _fc(['date', 'voucher date'])
    party_col  = _fc(['party name', 'customer name', 'party', 'name', 'ledger'])
    amt_col    = _fc(['net amount', 'amount', 'total amount', 'bill amount', 'credit'])
    ref_col    = _fc(['vch no.', 'vch no', 'voucher no', 'voucher number', 'ref no'])
    mode_col   = _fc(['payment mode', 'bank', 'mode'])
    type_col   = _fc(['voucher type', 'vch type', 'type'])
    inv_col    = _fc(['invoice no', 'against ref', 'ref invoice', 'bill no'])

    if not date_col or not amt_col:
        logger.warning("Busy payments: could not find required date/amount columns")
        return pd.DataFrame(), company

    records = []
    for _, row in df.iterrows():
        date = pd.to_datetime(row.get(date_col, ''), errors='coerce') if date_col else pd.NaT
        if pd.isna(date):
            continue

        amt_raw = row.get(amt_col, 0)
        amount  = abs(float(str(amt_raw).replace(',', '').strip() or 0))
        if amount == 0:
            continue

        vch_type = str(row.get(type_col, '') or '').strip().lower() if type_col else ''
        # Only include receipt/sales vouchers — skip payment vouchers (outflows)
        if vch_type and any(k in vch_type for k in ['payment', 'purchase', 'contra', 'journal']):
            continue

        party  = str(row.get(party_col, '') or '').strip() if party_col else ''
        ref    = str(row.get(ref_col,   '') or '').strip() if ref_col   else ''
        mode   = str(row.get(mode_col,  '') or '').strip() if mode_col  else ''
        inv_no = str(row.get(inv_col,   '') or '').strip() if inv_col   else ''

        if any(k in party.lower() for k in ['total', 'grand total', 'subtotal']):
            continue

        records.append({
            'amount':     amount,
            'date':       date,
            'gateway':    'Busy',
            'pay_id':     ref,
            'invoice_no': inv_no,
            'customer':   party,
            'currency':   'INR',
            'status':     'paid',
            'pay_mode':   mode,
        })

    result = pd.DataFrame(records)
    logger.info(f"Busy payments: {len(result)} records, company={company}")
    return result, company




def load_receivable_details(file_bytes: bytes) -> pd.DataFrame:
    """
    Load Zoho Books Receivable Details export.
    Provides line-item product/service breakdown per invoice for reconciliation.
    """
    raw = pd.read_excel(io.BytesIO(file_bytes), header=None)
    header_row = 1
    for i, row in raw.iterrows():
        if 'item_id' in [str(v).lower().strip() for v in row.tolist()]:
            header_row = i
            break
    df = pd.read_excel(io.BytesIO(file_bytes), header=header_row)
    df.columns = [str(c).strip().lower() for c in df.columns]
    df['invoice_no']   = df.get('transaction_number', '').fillna('').astype(str)
    df['customer']     = df.get('customer_name', '').fillna('').astype(str)
    df['date']         = pd.to_datetime(df.get('transaction_date', pd.NaT), errors='coerce')
    df['status']       = df.get('status', '').fillna('').astype(str)
    df['currency']     = df.get('currency_code', 'INR').fillna('INR').astype(str)
    df['bcy_total']    = pd.to_numeric(df.get('bcy_total', 0), errors='coerce').fillna(0)
    df['product_name'] = df.get('product_name', '').fillna('').astype(str)
    df['item_name']    = df.get('item_name', '').fillna('').astype(str)
    df['pay_id']       = df.get('invoice.cf.paymentid', '').fillna('').astype(str)
    df['ref_no']       = df.get('reference_number', '').fillna('').astype(str)
    logger.info(f"Receivable Details: {len(df)} line items")
    return df


def load_stripe_balance_summary(file_bytes: bytes) -> pd.DataFrame:
    """
    Load Stripe Balance Summary (INR) — high-level category totals.
    This is a summary file (starting balance, charges, fees, payouts, ending balance),
    not transaction-level data. Stored for reference in the report.
    """
    df = pd.read_csv(io.BytesIO(file_bytes))
    df.columns = [str(c).strip().lower() for c in df.columns]
    df['net_amount'] = pd.to_numeric(df.get('net_amount', 0), errors='coerce').fillna(0)
    df['currency']   = df.get('currency', 'inr').fillna('inr').astype(str)
    logger.info(f"Stripe Balance Summary: {len(df)} rows")
    return df


def load_phonepe_refund(file_bytes: bytes) -> pd.DataFrame:
    """
    Load PhonePe refund/reversal transaction file.
    Different schema from the main PhonePe transaction file.
    """
    df = pd.read_csv(io.BytesIO(file_bytes))
    df.columns = [str(c).strip() for c in df.columns]
    df['amount']    = pd.to_numeric(df.get('Transaction Amount', 0), errors='coerce').fillna(0)
    df['date']      = pd.to_datetime(df.get('Transaction Date', pd.NaT), errors='coerce', dayfirst=True)
    df['pay_id']    = df.get('Merchant Order Id', '').fillna('').astype(str)
    df['ref_id']    = df.get('Forward Merchant Transaction Id', '').fillna('').astype(str)
    df['status']    = df.get('Transaction Status', '').fillna('').astype(str)
    df['type']      = df.get('Transaction Type', 'REFUND_TRANSACTION').fillna('').astype(str)
    df['gateway']   = 'PhonePe'
    df['is_refund'] = True
    logger.info(f"PhonePe Refunds: {len(df)} records")
    return df

def load_all_files(erp_files: list, gateway_files: list) -> dict:
    result = {
        'payments_received':    pd.DataFrame(),
        'invoice_details':      pd.DataFrame(),
        'receivable_details':   pd.DataFrame(),
        'phonepe':              pd.DataFrame(),
        'phonepe_refunds':      pd.DataFrame(),
        'cashfree':             pd.DataFrame(),
        'stripe':               pd.DataFrame(),
        'stripe_balance':       pd.DataFrame(),
        'zoho_payments':        pd.DataFrame(),
        'razorpay':             pd.DataFrame(),
        'payu':                 pd.DataFrame(),
        'bank':                 pd.DataFrame(),
        'company':              None,
        'detected':             [],
        'errors':               [],
    }
    for filename, file_bytes in erp_files + gateway_files:
        ftype = detect_file_type(file_bytes, filename)
        logger.info(f"'{filename}' -> {ftype}")
        try:
            if ftype == 'payments_received':
                df, company = load_payments_received(file_bytes)
                result['payments_received'] = df
                if company: result['company'] = company
                result['detected'].append(f"Payments Received ({len(df)} records)")
            elif ftype == 'invoice_details':
                df = load_invoice_details(file_bytes)
                result['invoice_details'] = df
                result['detected'].append(f"Invoice Details ({len(df)} records)")
            elif ftype == 'phonepe':
                # Distinguish refund file by filename or Transaction Type column
                is_refund_file = (
                    'refund' in filename.lower() or
                    'reversal' in filename.lower()
                )
                if is_refund_file:
                    df = load_phonepe_refund(file_bytes)
                    existing = result['phonepe_refunds']
                    result['phonepe_refunds'] = pd.concat([existing, df], ignore_index=True) if not existing.empty else df
                    result['detected'].append(f"PhonePe Refunds ({len(df)} records)")
                else:
                    df = load_phonepe(file_bytes)
                    existing = result['phonepe']
                    result['phonepe'] = pd.concat([existing, df], ignore_index=True) if not existing.empty else df
                    result['detected'].append(f"PhonePe ({len(df)} records)")
            elif ftype == 'cashfree':
                df = load_cashfree(file_bytes)
                result['cashfree'] = df
                result['detected'].append(f"Cashfree ({len(df)} records)")
            elif ftype == 'stripe':
                df = load_stripe(file_bytes)
                result['stripe'] = df
                result['detected'].append(f"Stripe ({len(df)} records)")
            elif ftype == 'stripe_balance_summary':
                df = load_stripe_balance_summary(file_bytes)
                result['stripe_balance'] = df
                result['detected'].append(f"Stripe Balance Summary ({len(df)} rows)")
            elif ftype == 'receivable_details':
                df = load_receivable_details(file_bytes)
                result['receivable_details'] = df
                result['detected'].append(f"Receivable Details ({len(df)} line items)")
            elif ftype == 'zoho_payments':
                df = load_zoho_payments(file_bytes, filename)
                result['zoho_payments'] = df
                result['detected'].append(f"Zoho Payments ({len(df)} records)")
            elif ftype == 'razorpay':
                df = load_razorpay(file_bytes, filename)
                result['razorpay'] = df
                result['detected'].append(f"Razorpay ({len(df)} records)")
            elif ftype == 'payu':
                df = load_payu(file_bytes, filename)
                result['payu'] = df
                result['detected'].append(f"PayU ({len(df)} records)")
            elif ftype == 'tally_payments':
                df, company = load_tally_payments(file_bytes, filename)
                if not df.empty:
                    # Merge into payments_received (same schema)
                    existing = result['payments_received']
                    result['payments_received'] = pd.concat([existing, df], ignore_index=True) if not existing.empty else df
                    if company and not result['company']: result['company'] = company
                    result['detected'].append(f"Tally Payments ({len(df)} records)")
                else:
                    result['errors'].append(f"Tally payments file could not be parsed: {filename}")
            elif ftype == 'busy_payments':
                df, company = load_busy_payments(file_bytes, filename)
                if not df.empty:
                    existing = result['payments_received']
                    result['payments_received'] = pd.concat([existing, df], ignore_index=True) if not existing.empty else df
                    if company and not result['company']: result['company'] = company
                    result['detected'].append(f"Busy Payments ({len(df)} records)")
                else:
                    result['errors'].append(f"Busy payments file could not be parsed: {filename}")
            elif ftype == 'bank':
                df = load_bank(file_bytes, filename)
                result['bank'] = df
                result['detected'].append(f"Bank Statement ({len(df)} records)")
            else:
                result['errors'].append(f"Unknown file type: {filename}")
        except Exception as e:
            logger.error(f"Error loading {filename}: {e}", exc_info=True)
            result['errors'].append(f"{filename}: {str(e)}")
    return result
