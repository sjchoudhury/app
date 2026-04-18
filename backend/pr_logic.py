"""Payment Reconciliation — Core Logic"""
import pandas as pd
import logging
from datetime import datetime
from typing import Dict, List, Optional

logger = logging.getLogger(__name__)

def _sanitize(obj):
    """Recursively convert numpy types to Python native for JSON serialization."""
    import numpy as np
    if isinstance(obj, dict):
        return {k: _sanitize(v) for k, v in obj.items()}
    if isinstance(obj, list):
        return [_sanitize(i) for i in obj]
    if isinstance(obj, (np.integer,)):
        return int(obj)
    if isinstance(obj, (np.floating,)):
        return float(obj)
    if isinstance(obj, (np.bool_,)):
        return bool(obj)
    if isinstance(obj, np.ndarray):
        return obj.tolist()
    return obj

def _f(n): return round(float(n or 0), 2)
def _d(a, b): return round(_f(a) - _f(b), 2)


def match_invoices_to_receipts(pr: pd.DataFrame, inv: pd.DataFrame) -> List[Dict]:
    pay_lookup    = {}
    invno_lookup  = {}
    if not pr.empty:
        for _, r in pr.iterrows():
            pid = str(r.get('pay_id','')).strip()
            if pid and pid != 'nan':
                pay_lookup[pid] = r
            ino = str(r.get('invoice_no','')).strip()
            if ino and ino != 'nan':
                invno_lookup.setdefault(ino, []).append(r)

    # Build customer → most-used gateway map for expected gateway suggestions
    customer_gw_map: Dict[str, str] = {}
    if not pr.empty:
        for _, r in pr.iterrows():
            cust = str(r.get('customer', '')).strip()
            gw   = str(r.get('gateway', '')).strip()
            if cust and cust not in ('', 'nan') and gw and gw not in ('', 'nan'):
                customer_gw_map[cust] = gw

    today = pd.Timestamp.now().normalize()

    results = []
    rows_src = inv.iterrows() if not inv.empty else iter([])

    if not inv.empty:
        for _, row in inv.iterrows():
            inv_no   = str(row.get('invoice_no','')).strip()
            pay_id   = str(row.get('pay_id','')).strip()
            status   = str(row.get('status','')).strip().lower()
            bcy      = _f(row.get('bcy_total', 0))
            fcy      = _f(row.get('fcy_total', 0))
            curr     = str(row.get('currency','INR')).strip()
            date     = row.get('date','')
            customer = str(row.get('customer','')).strip()
            display  = fcy if curr != 'INR' else bcy

            payment = None
            if pay_id and pay_id != 'nan' and pay_id in pay_lookup:
                payment = pay_lookup[pay_id]
            elif inv_no and inv_no in invno_lookup:
                payment = invno_lookup[inv_no][0]

            # Zero-value invoices (credit notes, adjustments) — not actionable
            if bcy == 0 and fcy == 0:
                gateway      = '—'
                pr_amount    = 0
                match_status = 'Not Applicable'
            elif payment is not None:
                gateway      = str(payment.get('gateway','')).strip()
                pr_amount    = _f(payment.get('amount', 0))
                match_status = 'Matched'
            elif status == 'paid':
                gateway      = 'Unlinked'
                pr_amount    = bcy
                match_status = 'Paid — Unlinked'
            else:
                gateway      = '—'
                pr_amount    = 0
                match_status = 'Outstanding'

            # ── New fields: days overdue, remark, expected gateway ──
            days_overdue = ''
            remark       = ''
            exp_gw       = ''

            if match_status == 'Not Applicable':
                pass  # zero-value — nothing to flag

            elif match_status == 'Outstanding':
                try:
                    d = pd.Timestamp(date) if not isinstance(date, pd.Timestamp) else date
                    days_overdue = max(0, (today - d.normalize()).days)
                except Exception:
                    days_overdue = ''
                if isinstance(days_overdue, int):
                    if days_overdue > 30:
                        remark = f'Overdue by {days_overdue} days — urgent follow up required'
                    elif days_overdue > 14:
                        remark = f'{days_overdue} days since invoicing — payment due soon'
                    else:
                        remark = f'{days_overdue} days since invoicing — within payment terms'
                exp_gw = customer_gw_map.get(customer, '—')

            elif match_status == 'Paid — Unlinked':
                remark = 'Payment received but not linked to this invoice in Zoho — manual mapping needed'
                exp_gw = customer_gw_map.get(customer, '—')
            # Outstanding: gateway irrelevant — action is the same regardless

            results.append({
                'Invoice No':       inv_no,
                'Date':             date.strftime('%d-%m-%Y') if hasattr(date,'strftime') else str(date)[:10],
                'Customer':         customer,
                'Currency':         curr,
                'Invoice Amount':   display,
                'BCY Amount':       bcy,
                'Receipt Amount':   pr_amount,
                'Diff':             _d(bcy, pr_amount),
                'Gateway':          gateway,
                'Status':           match_status,
                'GST Treatment':    str(row.get('gst_treatment','')),
                'GSTIN':            str(row.get('gst_no','')),
                'CGST':             _f(row.get('cgst',0)),
                'SGST':             _f(row.get('sgst',0)),
                'IGST':             _f(row.get('igst',0)),
                'Taxable Value':    _f(row.get('taxable_value',0)),
                'Days Overdue':     days_overdue,
                'Remark':           remark,
                'Expected Gateway': exp_gw,
            })
    else:
        for _, row in pr.iterrows():
            results.append({
                'Invoice No':     str(row.get('invoice_no','')),
                'Date':           row['date'].strftime('%d-%m-%Y') if hasattr(row.get('date'),'strftime') else '',
                'Customer':       str(row.get('customer','')),
                'Currency':       str(row.get('currency','INR')),
                'Invoice Amount': _f(row.get('amount',0)),
                'BCY Amount':     _f(row.get('amount',0)),
                'Receipt Amount': _f(row.get('amount',0)),
                'Diff':           0,
                'Gateway':        str(row.get('gateway','')),
                'Status':         'Matched',
                'GST Treatment':  '', 'GSTIN': '',
                'CGST': 0, 'SGST': 0, 'IGST': 0, 'Taxable Value': 0,
            })

    return results


def build_payment_summary(pr: pd.DataFrame, inv: pd.DataFrame) -> Dict:
    gateway_summary = []
    if not pr.empty:
        for gw, grp in pr.groupby('gateway'):
            auto = grp[grp['pay_mode'].str.lower() == 'autotransaction']
            cash = grp[grp['pay_mode'].str.lower() == 'cash']
            gateway_summary.append({
                'gateway': gw, 'autotxn': _f(auto['amount'].sum()),
                'cash': _f(cash['amount'].sum()), 'total': _f(grp['amount'].sum()), 'count': len(grp),
            })
        gateway_summary.append({
            'gateway': 'Grand Total',
            'autotxn': _f(pr[pr['pay_mode'].str.lower()=='autotransaction']['amount'].sum()),
            'cash':    _f(pr[pr['pay_mode'].str.lower()=='cash']['amount'].sum()),
            'total':   _f(pr['amount'].sum()), 'count': len(pr),
        })

    currency_summary = []
    if not inv.empty:
        for status_grp, sdf in inv.groupby('status'):
            for curr, cdf in sdf.groupby('currency'):
                currency_summary.append({
                    'status': status_grp, 'currency': curr,
                    'basic_sale':      _f(cdf['taxable_value'].sum()),
                    'amount_with_tax': _f(cdf['bcy_total'].sum()),
                    'count': len(cdf),
                })

    return {
        'gateway_summary':  gateway_summary,
        'currency_summary': currency_summary,
        'total_collected':  _f(pr['amount'].sum()) if not pr.empty else 0,
        'total_invoiced':   _f(inv[inv['status']=='paid']['bcy_total'].sum()) if not inv.empty else 0,
    }


def build_invoice_payment_reco(pr: pd.DataFrame, inv: pd.DataFrame) -> Dict:
    rows = []
    if not inv.empty:
        paid = inv[inv['status'] == 'paid']
        for curr in sorted(paid['currency'].unique()):
            inv_c  = paid[paid['currency'] == curr]
            pr_c   = pr[pr['currency'] == curr] if not pr.empty else pd.DataFrame()
            inv_bcy = _f(inv_c['bcy_total'].sum())
            pr_tot  = _f(pr_c['amount'].sum()) if not pr_c.empty else 0
            diff    = _d(inv_bcy, pr_tot)
            reason  = ''
            if curr != 'INR' and abs(diff) > 0:
                reason = 'FC charges / exchange rate diff'
            elif abs(diff) > 1:
                reason = 'Timing difference'
            rows.append({'currency': curr, 'inv_bcy': inv_bcy, 'pr_total': pr_tot,
                         'diff': diff, 'count': len(inv_c), 'reason': reason})

    total_inv = sum(r['inv_bcy'] for r in rows)
    total_pr  = sum(r['pr_total'] for r in rows)
    return {'rows': rows, 'total_inv': _f(total_inv),
            'total_pr': _f(total_pr), 'total_diff': _d(total_inv, total_pr)}


def build_gateway_summaries(pr: pd.DataFrame, pp, cf, st, zp, rz=None, pu=None) -> List[Dict]:
    summaries = []
    gw_map = [
        ('PhonePe',       'Phonepe',        pp),
        ('Cashfree',      'Cashfree',        cf),
        ('Stripe',        'Stripe',          st),
        ('Zoho Payments', 'Zoho Payments',   zp),
        ('Razorpay',      'Razorpay',        rz if rz is not None else pd.DataFrame()),
        ('PayU',          'PayU',            pu if pu is not None else pd.DataFrame()),
    ]
    for gw_name, gw_key, stmt in gw_map:
        pr_gw = pr[pr['gateway'].str.contains(gw_key, case=False, na=False)] if not pr.empty else pd.DataFrame()
        zoho_receipts = _f(pr_gw['amount'].sum()) if not pr_gw.empty else 0

        is_empty = stmt is None or (hasattr(stmt, 'empty') and stmt.empty)
        if is_empty:
            if zoho_receipts == 0: continue
            summaries.append({'gateway': gw_name, 'zoho_receipts': zoho_receipts,
                               'stmt_receipts': None, 'charges': None, 'refunds': None,
                               'payout': None, 'diff': None, 'has_statement': False,
                               'mode_breakup': {}, 'errored': 0})
            continue

        if gw_name == 'PhonePe':
            comp = stmt[stmt['status'] == 'COMPLETED']
            stmt_r = _f(comp['amount'].sum())
            charges = 0; refunds = 0; payout = 0
            mode_breakup = {'UPI': _f(comp['upi'].sum()), 'Credit Card': _f(comp['cc'].sum()),
                             'Debit Card': _f(comp['dc'].sum())}
            errored = _f(stmt[stmt['status'] != 'COMPLETED']['amount'].sum())
        elif gw_name == 'Cashfree':
            succ = stmt[stmt['status'] == 'SUCCESS']
            stmt_r = _f(succ['amount'].sum())
            charges = 0; refunds = 0; payout = 0
            mode_breakup = dict(succ['mode'].value_counts().head(5)) if 'mode' in succ.columns else {}
            errored = 0
        elif gw_name == 'Stripe':
            paid = stmt[stmt['status'] == 'Paid']
            stmt_r = _f(paid['amount_inr'].sum())
            charges = _f(paid['fee'].sum()); refunds = _f(paid['refund_inr'].sum()); payout = 0
            mode_breakup = {}; errored = 0
        elif gw_name == 'Zoho Payments':
            chg = stmt[stmt['type'] == 'charge']
            ref = stmt[stmt['type'] == 'refund']
            pay = stmt[stmt['type'] == 'payout']
            stmt_r = _f(chg['amount'].sum())
            charges = _f(chg['fee'].sum()); refunds = _f(ref['amount'].sum()); payout = _f(pay['amount'].sum())
            mode_breakup = dict(chg['mode'].value_counts().head(5)) if 'mode' in chg.columns else {}
            errored = 0
        elif gw_name == 'Razorpay':
            # Razorpay: 'captured' = successful payment
            cap = stmt[stmt['status'].str.lower() == 'captured'] if 'status' in stmt.columns else stmt
            stmt_r  = _f(cap['amount'].sum())
            charges = _f(cap['fee'].sum())  if 'fee'  in cap.columns else 0
            refunds = _f(stmt[stmt['status'].str.lower() == 'refunded']['amount'].sum())                       if 'status' in stmt.columns else 0
            payout  = 0
            mode_breakup = dict(cap['mode'].value_counts().head(5)) if 'mode' in cap.columns else {}
            errored = _f(stmt[stmt['status'].str.lower() == 'failed']['amount'].sum())                       if 'status' in stmt.columns else 0
        elif gw_name == 'PayU':
            # PayU: 'success' = successful payment
            succ = stmt[stmt['status'].str.lower() == 'success'] if 'status' in stmt.columns else stmt
            stmt_r  = _f(succ['amount'].sum())
            charges = 0; payout = 0
            refunds = _f(stmt[stmt['status'].str.lower() == 'failure']['amount'].sum())                       if 'status' in stmt.columns else 0
            mode_breakup = dict(succ['mode'].value_counts().head(5)) if 'mode' in succ.columns else {}
            errored = refunds
        else:
            stmt_r = 0; charges = 0; refunds = 0; payout = 0; mode_breakup = {}; errored = 0

        summaries.append({
            'gateway': gw_name, 'zoho_receipts': zoho_receipts, 'stmt_receipts': stmt_r,
            'charges': charges, 'refunds': refunds, 'payout': payout,
            'diff': _d(stmt_r, zoho_receipts), 'has_statement': True,
            'mode_breakup': mode_breakup, 'errored': errored,
        })
    return summaries


def build_stripe_currency_breakup(st, pr: pd.DataFrame) -> dict:
    if st is None or (hasattr(st, 'empty') and st.empty):
        return {}
    paid = st[st['status'] == 'Paid']
    rows = []
    for curr in sorted(paid['currency'].unique()):
        cdf = paid[paid['currency'] == curr]
        rows.append({'currency': curr, 'fc_amount': _f(cdf['amount_fc'].sum()),
                     'inr_stripe': _f(cdf['amount_inr'].sum()), 'fee': _f(cdf['fee'].sum()),
                     'tax_on_fee': _f(cdf['tax_on_fee'].sum()), 'refunds': _f(cdf['refund_inr'].sum()),
                     'count': len(cdf)})
    pr_st = pr[pr['gateway'].str.contains('Stripe', case=False, na=False)] if not pr.empty else pd.DataFrame()
    return {'rows': rows, 'total_stmt': _f(paid['amount_inr'].sum()),
            'total_zoho': _f(pr_st['amount'].sum()) if not pr_st.empty else 0,
            'total_diff': _d(_f(paid['amount_inr'].sum()), _f(pr_st['amount'].sum()) if not pr_st.empty else 0)}


def build_bank_summary(bank: pd.DataFrame) -> dict:
    if bank is None or (hasattr(bank, 'empty') and bank.empty):
        return {}
    credits = bank[bank['credit'] > 0] if 'credit' in bank.columns else pd.DataFrame()
    if credits.empty:
        return {}
    def _extract(kw):
        if 'description' not in credits.columns: return 0, 0
        rows = credits[credits['description'].str.upper().str.contains(kw.upper(), na=False)]
        return _f(rows['credit'].sum()), len(rows)
    entries = [('PhonePe','PHONEPE'),('Stripe','STRIPE'),('Cashfree','CASHFREE'),
               ('Zoho Payments','ZOHO PAYMENT')]
    rows = []
    total = 0
    for label, kw in entries:
        amt, cnt = _extract(kw)
        if amt > 0:
            rows.append({'particulars': label, 'amount': amt, 'entries': cnt})
            total += amt
    return {'rows': rows, 'total': _f(total),
            'total_credits': _f(credits['credit'].sum()) if 'credit' in credits.columns else 0}


def run_reconciliation(loaded: dict) -> dict:
    pr   = loaded['payments_received']
    inv  = loaded['invoice_details']
    pp   = loaded['phonepe']
    cf   = loaded['cashfree']
    st   = loaded['stripe']
    zp   = loaded['zoho_payments']
    rz   = loaded.get('razorpay',  pd.DataFrame())
    pu   = loaded.get('payu',      pd.DataFrame())
    bank = loaded['bank']

    if pr.empty:
        raise ValueError("Payments Received file is required but was not found.")

    period = ''
    if 'date' in pr.columns:
        dates = pr['date'].dropna()
        if len(dates): period = dates.min().strftime('%b %Y')

    invoice_matching = match_invoices_to_receipts(pr, inv)
    payment_summary  = build_payment_summary(pr, inv)
    inv_payment_reco = build_invoice_payment_reco(pr, inv)
    gw_summaries     = build_gateway_summaries(pr, pp, cf, st, zp, rz, pu)
    stripe_breakup   = build_stripe_currency_breakup(st, pr)
    bank_summary     = build_bank_summary(bank)

    matched        = sum(1 for r in invoice_matching if r['Status'] == 'Matched')
    unlinked       = sum(1 for r in invoice_matching if r['Status'] == 'Paid — Unlinked')
    outstanding    = sum(1 for r in invoice_matching if r['Status'] == 'Outstanding')
    not_applicable = sum(1 for r in invoice_matching if r['Status'] == 'Not Applicable')
    # match_pct excludes zero-value invoices from denominator
    actionable     = len(invoice_matching) - not_applicable

    gateway_reco = build_gateway_reco_detailed(loaded)

    probable_matches = find_probable_matches(gateway_reco, invoice_matching)

    raw = {
        'company':        loaded.get('company'),
        'period':         period,
        'generated':      datetime.now().strftime('%d-%m-%Y'),
        'detected_files': loaded.get('detected', []),
        'errors':         loaded.get('errors', []),
        'summary': {
            'total_invoices': len(invoice_matching), 'matched': matched, 'not_applicable': not_applicable,
            'unlinked': unlinked, 'outstanding': outstanding,
            'match_pct': round(matched / max(actionable, 1) * 100, 1),
            'total_collected': payment_summary['total_collected'],
            'total_invoiced':  payment_summary['total_invoiced'],
        },
        'invoice_matching':  invoice_matching,
        'payment_summary':   payment_summary,
        'inv_payment_reco':  inv_payment_reco,
        'gateway_summaries': gw_summaries,
        'stripe_breakup':    stripe_breakup,
        'bank_summary':      bank_summary,
        'gateway_reco':      gateway_reco,
        'probable_matches':  probable_matches,
    }
    return _sanitize(raw)


# ══════════════════════════════════════════════════════════════════════════════
#  CA-FORMAT GATEWAY RECONCILIATION  (detailed, per your manual Excel format)
# ══════════════════════════════════════════════════════════════════════════════

def build_gateway_reco_detailed(loaded: dict) -> dict:
    """Build detailed CA-level gateway recon data matching the manual Excel format."""
    pr   = loaded['payments_received']
    st   = loaded.get('stripe',   pd.DataFrame())
    pp   = loaded.get('phonepe',  pd.DataFrame())
    cf   = loaded.get('cashfree', pd.DataFrame())
    zp   = loaded.get('zoho_payments', pd.DataFrame())
    bank = loaded.get('bank',     pd.DataFrame())

    result = {
        'stripe':       _stripe_detailed(pr, st, bank),
        'phonepe':      _phonepe_detailed(pr, pp, bank),
        'zoho_payments':_zoho_payments_detailed(pr, zp, bank),
        'cashfree':     _cashfree_detailed(pr, cf, bank),
        'bank_detail':  _bank_detail(bank),
    }
    return _sanitize(result)


def _bank_credits(bank: pd.DataFrame):
    """Return credits-only DF with normalised column names."""
    if bank is None or (hasattr(bank,'empty') and bank.empty):
        return pd.DataFrame()
    # support both loader formats
    dep_col  = 'deposit'  if 'deposit'  in bank.columns else \
               'credit'   if 'credit'   in bank.columns else None
    desc_col = 'description' if 'description' in bank.columns else \
               'narration'   if 'narration'   in bank.columns else None
    if not dep_col or not desc_col:
        return pd.DataFrame()
    b = bank.copy()
    b['_dep']  = pd.to_numeric(b[dep_col],  errors='coerce').fillna(0)
    b['_desc'] = b[desc_col].astype(str)
    return b[b['_dep'] > 0]


def _bank_gw(bank: pd.DataFrame, keyword: str):
    cred = _bank_credits(bank)
    if cred.empty: return 0.0, 0
    rows = cred[cred['_desc'].str.upper().str.contains(keyword.upper(), na=False)]
    return float(rows['_dep'].sum()), len(rows)


def _stripe_detailed(pr: pd.DataFrame, st: pd.DataFrame, bank: pd.DataFrame) -> dict:
    if st is None or (hasattr(st,'empty') and st.empty):
        return {}

    for col,raw in [('amount_inr','Converted Amount'),('amount_fc','Amount'),
                    ('fee','Fee'),('refund_inr','Amount Refunded')]:
        if col not in st.columns and raw in st.columns:
            st[col] = pd.to_numeric(st[raw], errors='coerce').fillna(0)
        elif col not in st.columns:
            st[col] = 0.0

    st_paid = st[st.get('status', st.get('Status','')) == 'Paid'].copy() \
        if 'status' in st.columns or 'Status' in st.columns else st.copy()

    # normalise status
    for s_col in ('status','Status'):
        if s_col in st.columns:
            st_paid = st[st[s_col] == 'Paid'].copy()
            break

    pr_st = pr[pr['gateway'].str.contains('Stripe', case=False, na=False)].copy() \
        if not pr.empty else pd.DataFrame()

    # ── currency table ─────────────────────────────────────────────────────
    curr_col = 'currency' if 'currency' in st_paid.columns else 'Currency'
    id_col   = 'id'       if 'id'       in st_paid.columns else st_paid.columns[0]
    dt_col   = next((c for c in ('Created date (UTC)','date','Date') if c in st_paid.columns), None)

    currency_rows = []
    for curr, g in st_paid.groupby(curr_col):
        curr_up = curr.upper()
        inr_stmt = round(g['amount_inr'].sum(), 2)
        fees     = round(g['fee'].sum(), 2)
        tax_fees = round(fees * 0.18, 2)
        fc_amt   = round(g['amount_fc'].sum(), 2)
        count    = len(g)
        pr_curr  = pr_st[pr_st['currency'] == curr_up] if not pr_st.empty else pd.DataFrame()
        inr_books = round(pr_curr['amount'].sum(), 2) if not pr_curr.empty else 0.0
        diff = round(inr_stmt - inr_books, 2)
        currency_rows.append({
            'currency': curr_up, 'fc': fc_amt, 'inr_statement': inr_stmt,
            'inr_books': inr_books, 'diff': diff,
            'fees': fees, 'tax_on_fees': tax_fees, 'count': count,
        })

    # ── diff details: match stmt vs books by (currency, amount≈) ──────────
    diff_summary = []   # { type, currency, count, total, remark }
    diff_detail  = []   # { date, currency, fc, inr_stmt, inr_books, customer, invoice, remark }

    for curr_up in sorted(set(r['currency'] for r in currency_rows)):
        curr_lo = curr_up.lower()
        g_stmt  = st_paid[st_paid[curr_col].str.lower() == curr_lo].copy()
        pr_curr = pr_st[pr_st['currency'] == curr_up].copy() if not pr_st.empty else pd.DataFrame()

        stmt_pool = list(g_stmt['amount_inr'])
        book_pool = list(pr_curr['amount']) if not pr_curr.empty else []

        missing_in_zoho_rows = []
        unmatched_book       = list(range(len(book_pool)))

        for si, sa in enumerate(stmt_pool):
            found = False
            for bi in list(unmatched_book):
                if abs(sa - book_pool[bi]) <= 2.0:
                    unmatched_book.remove(bi)
                    found = True
                    break
            if not found:
                row = g_stmt.iloc[si]
                missing_in_zoho_rows.append({
                    'date':       str(row[dt_col])[:16] if dt_col else '',
                    'currency':   curr_up,
                    'fc':         row['amount_fc'],
                    'inr_stmt':   row['amount_inr'],
                    'inr_books':  0,
                    'customer':   '',
                    'invoice':    '',
                    'remark':     'Missing in Payments Received (Zoho)',
                })

        missing_in_stmt_rows = []
        for bi in unmatched_book:
            pr_row = pr_curr.iloc[bi]
            missing_in_stmt_rows.append({
                'date':       str(pr_row.get('date',''))[:10],
                'currency':   curr_up,
                'fc':         0,
                'inr_stmt':   0,
                'inr_books':  pr_row.get('amount', 0),
                'customer':   str(pr_row.get('customer','')),
                'invoice':    str(pr_row.get('invoice_no','')),
                'remark':     'Missing in Stripe Statement',
            })

        fx_count = len(g_stmt) - len(missing_in_zoho_rows)
        fx_total = round(
            sum(r['inr_statement'] for r in currency_rows if r['currency']==curr_up) -
            sum(r['inr_books'] for r in currency_rows if r['currency']==curr_up) -
            sum(r['inr_stmt'] for r in missing_in_zoho_rows) +
            sum(r['inr_books'] for r in missing_in_stmt_rows),
            2)

        if missing_in_zoho_rows:
            diff_summary.append({'type':'Missing in Zoho','currency':curr_up,
                                  'count':len(missing_in_zoho_rows),
                                  'total':round(sum(r['inr_stmt'] for r in missing_in_zoho_rows),2)})
            diff_detail.extend(missing_in_zoho_rows)
        if missing_in_stmt_rows:
            diff_summary.append({'type':'Missing in Statement','currency':curr_up,
                                  'count':len(missing_in_stmt_rows),
                                  'total':round(sum(r['inr_books'] for r in missing_in_stmt_rows),2)})
            diff_detail.extend(missing_in_stmt_rows)
        if abs(fx_total) > 1 and fx_count > 0:
            diff_summary.append({'type':'FX rate difference','currency':curr_up,
                                  'count':fx_count, 'total':fx_total})

    # ── summary box ─────────────────────────────────────────────────────────
    customer_payments = round(pr_st['amount'].sum(), 2) if not pr_st.empty else 0.0
    cr_note_refund    = round(abs(st_paid.get('refund_inr', pd.Series([0])).sum()), 2)
    fees_total        = round(st_paid['fee'].sum(), 2)
    bank_received, bank_entries = _bank_gw(bank, 'STRIPE')
    # T/f to Kotak = net expected payout = stmt gross - fees
    tf_to_kotak = round(st_paid['amount_inr'].sum() - fees_total, 2)

    return {
        'currency_table':  currency_rows,
        'diff_summary':    diff_summary,
        'diff_detail':     diff_detail,
        'summary_box': {
            'customer_payments': customer_payments,
            'credit_note_refund': cr_note_refund,
            'charges':           fees_total,
            'tf_to_kotak':       tf_to_kotak,
            'received_in_kotak': bank_received,
            'bank_entries':      bank_entries,
        },
    }


def _phonepe_detailed(pr: pd.DataFrame, pp: pd.DataFrame, bank: pd.DataFrame) -> dict:
    pr_pp = pr[pr['gateway'].str.contains('Phonepe', case=False, na=False)].copy() \
        if not pr.empty else pd.DataFrame()

    mode_rows = []
    if not pp.empty:
        pp = pp.copy()
        for col in ('Transaction Amount','UPI Amount','Net Banking Amount',
                    'Credit card Amount','Debit card Amount'):
            if col in pp.columns:
                pp[col] = pd.to_numeric(pp[col], errors='coerce').fillna(0)

        status_col = 'Transaction Status' if 'Transaction Status' in pp.columns else None
        instr_col  = 'Instrument'         if 'Instrument'         in pp.columns else None

        mode_map = {'UPI':'UPI','CARD':'Credit/Debit Card','NET_BANKING':'Net Banking'}

        for instr, label in [('UPI','UPI'),('CARD','Credit/Debit Card'),('NET_BANKING','Net Banking')]:
            g = pp[pp[instr_col] == instr] if instr_col else pp
            total     = round(g['Transaction Amount'].sum(), 2)
            if status_col:
                errored   = round(g[g[status_col] != 'SUCCESS']['Transaction Amount'].sum(), 2)
                completed = round(g[g[status_col] == 'SUCCESS']['Transaction Amount'].sum(), 2)
            else:
                errored   = 0.0
                completed = total

            # map to Zoho — PhonePe doesn't expose mode in PR, so use proportion
            mode_rows.append({
                'mode': label, 'total': total,
                'errored': errored, 'completed': completed,
            })

        # Zoho total for PhonePe
        zoho_total = round(pr_pp['amount'].sum(), 2) if not pr_pp.empty else 0.0
        stmt_total = round(sum(r['completed'] for r in mode_rows), 2)

        # Distribute Zoho proportionally across modes for display
        for r in mode_rows:
            pct = r['completed'] / stmt_total if stmt_total else 0
            r['zoho_books'] = round(zoho_total * pct, 2)
            r['diff']       = round(r['completed'] - r['zoho_books'], 2)

        # Correct last row to absorb rounding
        if mode_rows:
            allocated = sum(r['zoho_books'] for r in mode_rows[:-1])
            mode_rows[-1]['zoho_books'] = round(zoho_total - allocated, 2)
            mode_rows[-1]['diff'] = round(mode_rows[-1]['completed'] - mode_rows[-1]['zoho_books'], 2)

    customer_payments = round(pr_pp['amount'].sum(), 2) if not pr_pp.empty else 0.0
    bank_received, bank_entries = _bank_gw(bank, 'PHONEPE')
    pp_total_stmt = round(sum(r['completed'] for r in mode_rows), 2)

    return {
        'mode_table': mode_rows,
        'summary_box': {
            'customer_payments': customer_payments,
            'credit_note_refund': 0.0,
            'charges':           0.0,
            'tf_to_kotak':       pp_total_stmt,
            'received_in_kotak': bank_received,
            'bank_entries':      bank_entries,
        },
    }


def _zoho_payments_detailed(pr: pd.DataFrame, zp: pd.DataFrame, bank: pd.DataFrame) -> dict:
    pr_zp = pr[pr['gateway'].str.contains('Zoho Payment', case=False, na=False)].copy() \
        if not pr.empty else pd.DataFrame()

    stmt_gross = 0.0; stmt_fee = 0.0; stmt_refund = 0.0; stmt_tax = 0.0
    if not zp.empty:
        zp = zp.copy()
        for col in ('Amount','NetAmount','Fee','TaxAmount'):
            if col in zp.columns:
                zp[col] = pd.to_numeric(zp[col], errors='coerce').fillna(0)
        tc = 'TransactionType' if 'TransactionType' in zp.columns else None
        if tc:
            charges = zp[zp[tc] == 'charge']
            refunds = zp[zp[tc].str.contains('refund', case=False, na=False)]
        else:
            charges = zp; refunds = pd.DataFrame()
        stmt_gross  = round(charges['Amount'].sum(), 2) if not charges.empty else 0.0
        stmt_fee    = round(charges['Fee'].sum(),    2) if not charges.empty else 0.0
        stmt_tax    = round(charges['TaxAmount'].sum(), 2) if not charges.empty else 0.0
        stmt_refund = round(abs(refunds['Amount'].sum()), 2) if not refunds.empty else 0.0

    zoho_gross   = round(pr_zp['amount'].sum(), 2) if not pr_zp.empty else 0.0
    stmt_net     = round(stmt_gross - stmt_fee - stmt_refund, 2)
    zoho_net     = round(zoho_gross - stmt_fee - stmt_refund, 2)   # fees not in PR

    bank_received, bank_entries = _bank_gw(bank, 'ZOHO')

    return {
        'reco': {
            'stmt_gross':  stmt_gross,  'zoho_gross':  zoho_gross,
            'gross_diff':  round(stmt_gross - zoho_gross, 2),
            'stmt_fee':    stmt_fee,    'stmt_tax':    stmt_tax,
            'stmt_refund': stmt_refund,
            'stmt_net':    stmt_net,    'zoho_net':    zoho_net,
            'net_diff':    round(stmt_net - zoho_net, 2),
        },
        'summary_box': {
            'customer_payments': zoho_gross,
            'credit_note_refund': stmt_refund,
            'charges':           stmt_fee,
            'tf_to_kotak':       bank_received,
            'received_in_kotak': bank_received,
            'bank_entries':      bank_entries,
        },
    }


def _cashfree_detailed(pr: pd.DataFrame, cf: pd.DataFrame, bank: pd.DataFrame) -> dict:
    pr_cf = pr[pr['gateway'].str.contains('Cashfree', case=False, na=False)].copy() \
        if not pr.empty else pd.DataFrame()

    cf_stmt = 0.0; diff_details = []
    if not cf.empty:
        cf = cf.copy()
        for col in ('Transaction Amount','Order Amount'):
            if col in cf.columns:
                cf[col] = pd.to_numeric(cf[col], errors='coerce').fillna(0)
        st_col = 'Transaction Status' if 'Transaction Status' in cf.columns else None
        cf_ok  = cf[cf[st_col] == 'SUCCESS'] if st_col else cf
        cf_fail= cf[cf[st_col] != 'SUCCESS'] if st_col else pd.DataFrame()
        cf_stmt = round(cf_ok['Transaction Amount'].sum(), 2)
        zoho_amts = sorted(pr_cf['amount'].tolist()) if not pr_cf.empty else []
        pool = list(zoho_amts)
        for _, row in cf_ok.iterrows():
            ca = row['Transaction Amount']
            found = False
            for i, pa in enumerate(pool):
                if abs(ca - pa) < 1:
                    pool.pop(i); found = True; break
            if not found:
                oid = row.get('Order Id','')
                diff_details.append({
                    'order_id': str(oid)[:30],
                    'amount':   ca,
                    'mode':     str(row.get('Payment Mode','')),
                    'remark':   'Collected by Cashfree — not recorded in Zoho Books',
                })
        for pa in pool:
            diff_details.append({
                'order_id': '',
                'amount':   pa,
                'mode':     '',
                'remark':   'In Zoho Books — no matching Cashfree SUCCESS transaction',
            })

    zoho_total = round(pr_cf['amount'].sum(), 2) if not pr_cf.empty else 0.0
    bank_received, bank_entries = _bank_gw(bank, 'CASHFREE')

    return {
        'stmt_total':   cf_stmt,
        'zoho_total':   zoho_total,
        'diff':         round(cf_stmt - zoho_total, 2),
        'diff_details': diff_details,
        'summary_box': {
            'customer_payments': zoho_total,
            'credit_note_refund': 0.0,
            'charges':           0.0,
            'tf_to_kotak':       bank_received,
            'received_in_kotak': bank_received,
            'bank_entries':      bank_entries,
        },
    }


def _bank_detail(bank: pd.DataFrame) -> dict:
    cred = _bank_credits(bank)
    if cred.empty:
        return {'rows': [], 'total': 0, 'entries': 0}

    keywords = [
        ('Stripe',        'STRIPE'),
        ('PhonePe',       'PHONEPE'),
        ('Zoho Payments', 'ZOHO PAYMENT'),
        ('Cashfree',      'CASHFREE'),
        ('FD Maturity',   'FD MATURITY'),
        ('Sweep IN',      'SWEEP TRF FROM'),
        ('Interest Income','INT. PD'),
        ('UPI / Other',   'UPI'),
    ]
    rows = []; accounted = 0.0
    for label, kw in keywords:
        sub = cred[cred['_desc'].str.upper().str.contains(kw.upper(), na=False)]
        if not sub.empty:
            amt = round(sub['_dep'].sum(), 2)
            rows.append({'label': label, 'amount': amt, 'entries': len(sub)})
            accounted += amt

    total_credits = round(cred['_dep'].sum(), 2)
    other = round(total_credits - accounted, 2)
    if abs(other) > 0.5:
        rows.append({'label': 'Other receipts', 'amount': other, 'entries': '—'})

    return {'rows': rows, 'total': total_credits,
            'total_entries': len(cred)}


# ══════════════════════════════════════════════════════════════════════════════
#  CROSS-SHEET PROBABLE MATCH  —  Link Stripe gaps to outstanding invoices
# ══════════════════════════════════════════════════════════════════════════════

def find_probable_matches(gateway_reco: dict, invoice_matching: list) -> list:
    """
    Cross-reference Stripe/Cashfree transaction gaps with outstanding invoices.
    Returns list of probable match dicts for display in the report.
    """
    probable = []

    # Build outstanding invoice lookup: { approx_amount: [invoice_row] }
    outstanding = [r for r in invoice_matching
                   if r.get('Status') == 'Outstanding'
                   and float(r.get('BCY Amount') or 0) > 0]

    # ── Stripe missing-in-Zoho transactions ──────────────────────────────
    st = gateway_reco.get('stripe', {})
    for txn in st.get('diff_detail', []):
        if 'Zoho' not in txn.get('remark', ''):   # only "Missing in Zoho"
            continue
        txn_inr = float(txn.get('inr_stmt', 0) or 0)
        if txn_inr <= 0:
            continue

        best_inv = None
        best_diff = float('inf')
        for inv in outstanding:
            inv_amt = float(inv.get('BCY Amount') or 0)
            diff = abs(txn_inr - inv_amt)
            # Allow up to 3% difference (FX rate between invoice date and payment date)
            if diff < best_diff and diff / max(txn_inr, 1) <= 0.03:
                best_diff = diff
                best_inv  = inv

        if best_inv:
            probable.append({
                'gateway':       'Stripe',
                'txn_date':      txn.get('date', ''),
                'txn_currency':  txn.get('currency', ''),
                'txn_fc':        txn.get('fc', ''),
                'txn_inr':       txn_inr,
                'inv_number':    best_inv.get('Invoice No', ''),
                'inv_customer':  best_inv.get('Customer', ''),
                'inv_amount':    float(best_inv.get('BCY Amount') or 0),
                'diff':          round(best_diff, 2),
                'diff_reason':   'FX rate difference between invoice date and Stripe settlement date',
                'action':        (
                    f'Create payment receipt in Zoho Books against invoice '
                    f'{best_inv.get("Invoice No","")} for '
                    f'{txn.get("currency","")} {txn.get("fc","")} '
                    f'(Rs {txn_inr:,.2f}). Match Stripe charge to this invoice.'
                ),
            })

    # ── Cashfree missing-in-Zoho ─────────────────────────────────────────
    cf = gateway_reco.get('cashfree', {})
    for txn in cf.get('diff_details', []):
        if 'not recorded' not in txn.get('remark', '').lower():
            continue
        txn_inr = float(txn.get('amount', 0) or 0)
        if txn_inr <= 0:
            continue

        best_inv = None
        best_diff = float('inf')
        for inv in outstanding:
            inv_amt = float(inv.get('BCY Amount') or 0)
            diff = abs(txn_inr - inv_amt)
            if diff < best_diff and diff / max(txn_inr, 1) <= 0.03:
                best_diff = diff
                best_inv  = inv

        if best_inv:
            probable.append({
                'gateway':      'Cashfree',
                'txn_date':     '',
                'txn_currency': 'INR',
                'txn_fc':       txn_inr,
                'txn_inr':      txn_inr,
                'inv_number':   best_inv.get('Invoice No', ''),
                'inv_customer': best_inv.get('Customer', ''),
                'inv_amount':   float(best_inv.get('BCY Amount') or 0),
                'diff':         round(best_diff, 2),
                'diff_reason':  'Exact or near-exact amount match',
                'action': (
                    f'Record payment of Rs {txn_inr:,.2f} in Zoho Books against '
                    f'invoice {best_inv.get("Invoice No","")}.'
                ),
            })

    return _sanitize(probable)


# ══════════════════════════════════════════════════════════════════════════════
#  EXCEPTION EXTRACTION  —  Pull carry-forward exceptions from gateway_reco
# ══════════════════════════════════════════════════════════════════════════════

def extract_exceptions_for_carry_forward(gateway_reco: dict) -> List[Dict]:
    """
    Extract all actionable exceptions from a gateway_reco result dict
    into a flat normalised list suitable for save_payment_exceptions().

    Covers:
      - Stripe: diff_detail rows (Missing in Zoho + Missing in Statement)
      - Cashfree: diff_details rows (not recorded in Zoho)
      - PhonePe: (no transaction-level gaps currently — skipped)
      - Zoho Payments: gross diff rows are summary-level, not per-transaction — skipped

    Each returned dict has:
        gateway, remark, currency, amount_inr, amount_fc (fc),
        customer, invoice_no (invoice), txn_date (date)
    """
    exceptions: List[Dict] = []

    # ── Stripe ────────────────────────────────────────────────────────────
    stripe = gateway_reco.get("stripe", {})
    for row in stripe.get("diff_detail", []):
        remark = row.get("remark", "")
        if not remark:
            continue
        amount_inr = float(row.get("inr_stmt", 0) or row.get("inr_books", 0) or 0)
        if amount_inr <= 0:
            continue
        exceptions.append({
            "gateway":    "Stripe",
            "remark":     remark,
            "currency":   row.get("currency", "USD"),
            "amount_fc":  float(row.get("fc", 0) or 0),
            "amount_inr": amount_inr,
            "customer":   row.get("customer", ""),
            "invoice_no": row.get("invoice", ""),
            "txn_date":   str(row.get("date", ""))[:16],
        })

    # ── Cashfree ──────────────────────────────────────────────────────────
    cashfree = gateway_reco.get("cashfree", {})
    for row in cashfree.get("diff_details", []):
        remark = row.get("remark", "")
        if not remark:
            continue
        amount_inr = float(row.get("amount", 0) or 0)
        if amount_inr <= 0:
            continue
        exceptions.append({
            "gateway":    "Cashfree",
            "remark":     remark,
            "currency":   "INR",
            "amount_fc":  amount_inr,
            "amount_inr": amount_inr,
            "customer":   "",
            "invoice_no": row.get("order_id", ""),
            "txn_date":   "",
        })

    return _sanitize(exceptions)
