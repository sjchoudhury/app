"""Payment Reconciliation — Finance Executive Report  (4 sheets, clean)"""
import io, logging
from datetime import datetime
from openpyxl import Workbook
from openpyxl.styles import Font, PatternFill, Alignment, Border, Side
from openpyxl.utils import get_column_letter

logger = logging.getLogger(__name__)


# ═══════════════════════════════════════════════════════════════════════════════
# MODULE-LEVEL PALETTE — shared by all sheet functions
# ═══════════════════════════════════════════════════════════════════════════════

# Background fills
C_DARK  = '1A237E'   # deep indigo  — header bands
C_NAVY  = '1565C0'   # navy blue    — section headers
C_BLUE  = '1976D2'   # mid blue     — totals / accents
C_LBLUE = 'BBDEFB'   # light blue   — KPI value cells
C_GREEN = 'E8F5E9'   # light green  — matched / ok
C_AMBER = 'FFF8E1'   # light amber  — warning
C_RED   = 'FFEBEE'   # light red    — error / gap
C_GRAY  = 'F5F5F5'   # light gray   — alternate rows / secondary
C_MID   = 'E3F2FD'   # sky blue     — mid-tone accent

# Foreground (font) colours
FG_WHITE = 'FFFFFF'
FG_BLUE  = '1565C0'
FG_DARK  = '1A237E'
FG_GREEN = '2E7D32'
FG_AMBER = 'F57F17'
FG_RED   = 'B71C1C'
FG_GRAY  = '757575'

# Gateway → header colour map
GW = {
    'PhonePe':        '5B2D8E',   # PhonePe purple
    'Phonepe':        '5B2D8E',
    'Balance with Phonepe': '5B2D8E',
    'Cashfree':       '00A650',   # Cashfree green
    'Balances with Cashfree': '00A650',
    'Stripe':         '635BFF',   # Stripe indigo
    'Balances with Payment Gateways (Stripe)': '635BFF',
    'Zoho Payments':  'E65100',   # Zoho orange
    'Zoho Payments Clearing': 'E65100',
    'Razorpay':       '02042B',   # Razorpay dark
    'PayU':           '003087',   # PayU blue
    'Kotak Current A/c - 2': '8B4513',
}


# ═══════════════════════════════════════════════════════════════════════════════
# MODULE-LEVEL HELPERS — shared by all sheet functions
# ═══════════════════════════════════════════════════════════════════════════════

from openpyxl.styles import Font, PatternFill, Alignment, Border, Side
from openpyxl.utils import get_column_letter


def _fill(c):
    return PatternFill('solid', fgColor=str(c).lstrip('#'))

def _font(bold=False, color='212121', size=10, italic=False):
    return Font(bold=bold, color=str(color).lstrip('#'), size=size,
                italic=italic, name='Calibri')

def _border():
    s = Side(style='thin', color='D0D0D0')
    return Border(left=s, right=s, top=s, bottom=s)

def _align(h='left', wrap=False):
    return Alignment(horizontal=h, vertical='center', wrap_text=wrap)


def W(ws, r, c, v='', bold=False, bg=None, fg='212121', h='left',
      size=10, wrap=False, italic=False):
    """Write a single cell with full formatting."""
    cell = ws.cell(row=r, column=c, value=v)
    cell.font      = _font(bold=bold, color=fg, size=size, italic=italic)
    cell.alignment = _align(h=h, wrap=wrap)
    cell.border    = _border()
    if bg:
        cell.fill = _fill(bg)
    return cell


def MRG(ws, r1, c1, r2, c2, v='', bold=False, bg=None, fg='212121',
        h='left', size=10, wrap=False, italic=False):
    """Merge cells and write with formatting."""
    ws.merge_cells(start_row=r1, start_column=c1, end_row=r2, end_column=c2)
    return W(ws, r1, c1, v, bold, bg, fg, h, size, wrap, italic)


def SW(ws, widths, start=1):
    """Set column widths. widths is a list starting from column `start`."""
    for i, w in enumerate(widths):
        ws.column_dimensions[get_column_letter(start + i)].width = w


def RH(ws, row, height):
    """Set row height."""
    ws.row_dimensions[row].height = height


def SECT(ws, row, c1, c2, title, bg=None, fg=None):
    """Section header spanning c1..c2."""
    bg = bg or C_NAVY
    fg = fg or FG_WHITE
    ws.row_dimensions[row].height = 16
    MRG(ws, row, c1, row, c2, f'  {title}', bold=True, bg=bg, fg=fg, size=10)


def HDR(ws, row, labels, start=1, bg=None, fg=None):
    """Write a header row."""
    bg = bg or C_DARK
    fg = fg or FG_WHITE
    ws.row_dimensions[row].height = 16
    for i, lbl in enumerate(labels):
        W(ws, row, start + i, lbl, bold=True, bg=bg, fg=fg, h='center', size=9)


def DIFF(ws, row, col, val):
    """Write a difference cell — green if zero, red if gap."""
    try:
        n = float(val or 0)
    except (TypeError, ValueError):
        n = 0.0
    if abs(n) < 0.01:
        bg, fg = C_GREEN, FG_GREEN
        txt = '+0.00'
    elif n > 0:
        bg, fg = C_GREEN, FG_GREEN
        txt = f'+{n:,.2f}'
    else:
        bg, fg = C_RED, FG_RED
        txt = f'{n:,.2f}'
    W(ws, row, col, txt, bold=abs(n) > 0.01, bg=bg, fg=fg, h='right', size=9)


def STATUS(ws, row, col, status):
    """Write a status badge cell."""
    m = {
        'Matched':         (C_GREEN, FG_GREEN),
        'Paid — Unlinked': (C_AMBER, FG_AMBER),
        'Outstanding':     (C_RED,   FG_RED),
        'Not Applicable':  (C_GRAY,  FG_GRAY),
    }
    bg, fg = m.get(status, (C_GRAY, FG_GRAY))
    W(ws, row, col, status, bold=True, bg=bg, fg=fg, h='center', size=9)



# ═══════════════════════════════════════════════════════════════════════════════
# SHEET 0 — EXECUTIVE SUMMARY (CFO / auditor one-pager)
# ═══════════════════════════════════════════════════════════════════════════════

def sheet_exec_summary(wb, data: dict):
    """One-page executive summary: KPIs, gateway breakdown, risk flags."""
    ws = wb.create_sheet(title='Executive Summary')
    ws.sheet_view.showGridLines = False

    # Re-use palette from file scope
    for col, w in [(1,3),(2,26),(3,22),(4,22),(5,22),(6,3)]:
        ws.column_dimensions[get_column_letter(col)].width = w
    ws.row_dimensions[1].height = 6

    def _fill(c): return PatternFill('solid', fgColor=c)
    def _font(bold=False, color='212121', size=10, italic=False):
        return Font(bold=bold, color=color, size=size, italic=italic, name='Calibri')
    def _bdr():
        s = Side(style='thin', color='D0D0D0')
        return Border(left=s, right=s, top=s, bottom=s)
    def _aln(h='left', wrap=False):
        return Alignment(horizontal=h, vertical='center', wrap_text=wrap)

    def W(r, c, v='', bold=False, bg=None, fg='212121', h='left', size=10, wrap=False):
        cell = ws.cell(row=r, column=c, value=v)
        cell.font      = _font(bold=bold, color=fg, size=size)
        cell.alignment = _aln(h=h, wrap=wrap)
        cell.border    = _bdr()
        if bg: cell.fill = _fill(bg)
        return cell

    def M(r1, c1, r2, c2, v='', bold=False, bg=None, fg='212121', h='left', size=10, wrap=False):
        ws.merge_cells(start_row=r1, start_column=c1, end_row=r2, end_column=c2)
        return W(r1, c1, v, bold, bg, fg, h, size, wrap)

    company  = data.get('company', '—')
    period   = data.get('period', '—')
    run_date = datetime.now().strftime('%d %b %Y, %H:%M')
    summary  = data.get('summary', {})

    # Header band
    ws.row_dimensions[2].height = 12
    ws.row_dimensions[3].height = 32
    ws.row_dimensions[4].height = 10
    M(2, 2, 2, 5, bg=C_DARK)
    M(3, 2, 3, 5, 'Payment Reconciliation — Executive Summary', True, C_DARK, FG_WHITE, 'left', 18)
    M(4, 2, 4, 5, bg=C_DARK)
    ws.row_dimensions[5].height = 6
    ws.row_dimensions[6].height = 16
    M(6, 2, 6, 3, f'Company: {company}', bg='E3F2FD', fg=FG_BLUE, size=10)
    M(6, 4, 6, 5, f'Period: {period}  |  Run: {run_date}', bg='E3F2FD', fg=FG_BLUE, size=10)
    ws.row_dimensions[7].height = 6

    # KPIs
    total_inv   = summary.get('total_invoices', 0)
    matched     = summary.get('matched', 0)
    outstanding = summary.get('outstanding', 0)
    collected   = summary.get('total_collected', 0)
    match_rate  = round(matched / max(total_inv, 1) * 100) if total_inv else 0

    gw_summaries = data.get('gateway_summaries', [])
    total_gw_gap = sum(abs(float(g.get('diff') or 0)) for g in gw_summaries if g.get('has_statement'))

    def _inr(v):
        try:
            n = float(v)
            if n >= 1e7: return f'₹{n/1e7:.2f} Cr'
            if n >= 1e5: return f'₹{n/1e5:.2f} L'
            return f'₹{n:,.0f}'
        except: return '—'

    rate_bg = C_GREEN if match_rate >= 95 else (C_AMBER if match_rate >= 80 else C_RED)
    rate_fg = FG_GREEN if match_rate >= 95 else (FG_AMBER if match_rate >= 80 else FG_RED)
    kpis = [
        ('Match Rate',     f'{match_rate}%',   rate_fg,  rate_bg),
        ('Matched',        str(matched),        FG_GREEN, C_GREEN),
        ('Outstanding',    str(outstanding),    FG_RED if outstanding > 0 else FG_GREEN, C_RED if outstanding > 0 else C_GREEN),
        ('Total Collected',_inr(collected),     FG_BLUE,  'E3F2FD'),
    ]
    kr = 8
    for r_off in [0,1,2,3]:
        ws.row_dimensions[kr+r_off].height = {0:13,1:28,2:13,3:6}[r_off]
    for i, (label, val, fg_c, bg_c) in enumerate(kpis):
        col = 2 + i
        W(kr,   col, label, False, bg_c, FG_GRAY,  'center', 9)
        W(kr+1, col, val,   True,  bg_c, fg_c,     'center', 18)
        W(kr+2, col, '',    False, bg_c)

    # Gateway breakdown
    gr = kr + 4
    ws.row_dimensions[gr].height = 14
    M(gr, 2, gr, 5, '  GATEWAY BREAKDOWN', True, C_NAVY, FG_WHITE, 'left', 10)
    hdr_r = gr + 1
    ws.row_dimensions[hdr_r].height = 13
    for ci, h in enumerate(['Gateway','Statement Total','Zoho Books Total','Difference'], 2):
        W(hdr_r, ci, h, True, 'E3F2FD', FG_BLUE, 'center', 9)
    for j, gw in enumerate(gw_summaries[:8]):
        rr = hdr_r + 1 + j
        ws.row_dimensions[rr].height = 15
        gname  = gw.get('gateway','—')
        stmt   = float(gw.get('stmt_receipts') or 0)
        zoho   = float(gw.get('zoho_receipts') or 0)
        diff   = float(gw.get('diff') or 0)
        diff_bg = C_GREEN if abs(diff) < 1 else (C_AMBER if abs(diff) < 500 else C_RED)
        diff_fg = FG_GREEN if abs(diff) < 1 else (FG_AMBER if abs(diff) < 500 else FG_RED)
        W(rr, 2, gname,           False, None,    FG_DARK,  'left',   9)
        W(rr, 3, _inr(stmt),      False, None,    FG_DARK,  'right',  9)
        W(rr, 4, _inr(zoho),      False, None,    FG_DARK,  'right',  9)
        W(rr, 5, _inr(abs(diff)), True,  diff_bg, diff_fg,  'center', 9)
    ws.row_dimensions[hdr_r + len(gw_summaries) + 1].height = 6

    # Risk flags
    risk_r = hdr_r + len(gw_summaries) + 2
    ws.row_dimensions[risk_r].height = 14
    M(risk_r, 2, risk_r, 5, '  RISK FLAGS', True, C_DARK, FG_WHITE, 'left', 10)
    risks = []
    if outstanding > 0:
        risks.append((f'🔴  {outstanding} outstanding invoice(s) — payment not yet received or matched', FG_RED, C_RED))
    if total_gw_gap > 1:
        risks.append((f'🟡  Gateway gap of {_inr(total_gw_gap)} detected — verify settlements vs Zoho Books', FG_AMBER, C_AMBER))
    prob = len(data.get('probable_matches', []))
    if prob > 0:
        risks.append((f'🔵  {prob} probable match(es) need manual review — amounts are close but not exact', FG_BLUE, 'E3F2FD'))
    if not risks:
        risks.append(('✅  No significant risks — payment reconciliation is clean', FG_GREEN, C_GREEN))
    for j, (msg, fg_c, bg_c) in enumerate(risks):
        r = risk_r + 1 + j
        ws.row_dimensions[r].height = 18
        M(r, 2, r, 5, f'  {msg}', False, bg_c, fg_c, 'left', 9, wrap=True)

    # Footer
    last = ws.max_row + 2
    ws.row_dimensions[last].height = 12
    M(last, 2, last, 5,
      f'  Report generated on {run_date} by FinRecon · Simplify Infotech',
      False, 'F5F5F5', '9E9E9E', 'left', 8)


# ══════════════════════════════════════════════════════════════════════════════
# SHEET 1 — SUMMARY
# ══════════════════════════════════════════════════════════════════════════════
def sheet_summary(wb, data):
    ws = wb.create_sheet('Summary')
    ws.sheet_view.showGridLines = False
    SW(ws, [2, 26, 20, 16, 16, 18, 2])

    s         = data.get('summary', {})
    company   = data.get('company', '')
    period    = data.get('period', '')
    generated = data.get('generated', '')
    total_inv = float(s.get('total_invoiced', 0) or 0)
    total_col = float(s.get('total_collected', 0) or 0)
    variance  = round(total_col - total_inv, 2)
    match_pct = float(s.get('match_pct', 0) or 0)
    matching  = data.get('invoice_matching', [])

    # ── Header ──────────────────────────────────────────────────────────────
    MRG(ws, 2, 2, 2, 6,
        f'{company}  —  Payment Reconciliation  —  {period}',
        bold=True, bg=C_DARK, fg=FG_WHITE, h='center', size=13)
    RH(ws, 2, 38)
    MRG(ws, 3, 2, 3, 6,
        f'Prepared: {generated}     |     For internal use only',
        italic=True, fg=FG_GRAY, bg=C_GRAY, h='center', size=9)

    # KPIs start at fixed row
    row = 5

    # ── KPI row ─────────────────────────────────────────────────────────────
    kpi_row = row
    RH(ws, kpi_row, 18); RH(ws, kpi_row + 1, 32)
    kpis = [
        (2, 'INVOICED',   f'Rs {total_inv:,.0f}',   C_DARK,   C_LBLUE,   FG_BLUE),
        (3, 'COLLECTED',  f'Rs {total_col:,.0f}',   '1B5E20', C_GREEN,   FG_GREEN),
        (4, 'MATCH RATE', f'{match_pct}%',           '4A0080', 'F3E5F5',  '6A1B9A'),
        (5, 'VARIANCE',
             f'Rs {abs(variance):,.0f}  {"Shortfall" if variance < -1 else "Surplus" if variance > 1 else "Nil"}',
             'B71C1C' if abs(variance) > 1 else '1B5E20',
             C_RED    if abs(variance) > 1 else C_GREEN,
             FG_RED   if abs(variance) > 1 else FG_GREEN),
    ]
    for col, lbl, val, bg_l, bg_v, fg_v in kpis:
        lc = ws.cell(row=kpi_row,     column=col, value=lbl)
        lc.font = _font(bold=True, color=FG_WHITE, size=8)
        lc.fill = _fill(bg_l); lc.alignment = _align(h='center'); lc.border = _border()
        vc = ws.cell(row=kpi_row + 1, column=col, value=val)
        vc.font = _font(bold=True, color=fg_v, size=13)
        vc.fill = _fill(bg_v); vc.alignment = _align(h='center'); vc.border = _border()

    # ── Gateway snapshot ────────────────────────────────────────────────────
    row = kpi_row + 3
    SECT(ws, row, 2, 6, 'COLLECTION BY GATEWAY')
    row += 1
    HDR(ws, row, ['Gateway', 'Collected (Rs)', '% Share', 'Transactions', 'Status'], start=2)
    row += 1

    ps      = data.get('payment_summary', {})
    gw_data = [g for g in ps.get('gateway_summary', []) if g['gateway'] != 'Grand Total']
    gw_tot  = sum(g['total'] for g in gw_data) or 1

    verdict = {}
    for g in data.get('gateway_summaries', []):
        if g.get('has_statement'):
            d = float(g.get('diff') or 0)
            verdict[g['gateway']] = ('Reconciled', C_GREEN, FG_GREEN) if abs(d) < 1 \
                                else (f'Gap  Rs {abs(d):,.0f}', C_RED, FG_RED)
        else:
            verdict[g['gateway']] = ('No statement', C_GRAY, FG_GRAY)

    for g in gw_data:
        gw   = g['gateway']
        pct  = round(g['total'] / gw_tot * 100, 1)
        gw_c = GW.get(gw, C_BLUE)
        v_lbl, v_bg, v_fg = verdict.get(gw, ('—', C_GRAY, FG_GRAY))
        W(ws, row, 2, gw,          bold=True, bg=gw_c,  fg=FG_WHITE)
        W(ws, row, 3, g['total'],              bg=C_GRAY, h='right')
        W(ws, row, 4, f'{pct}%',               bg=C_GRAY, h='center')
        W(ws, row, 5, g['count'],              bg=C_GRAY, h='center')
        W(ws, row, 6, v_lbl,       bold=True,  bg=v_bg,   fg=v_fg, h='center')
        row += 1

    gt = next((g for g in ps.get('gateway_summary', []) if g['gateway'] == 'Grand Total'), None)
    if gt:
        W(ws, row, 2, 'TOTAL', bold=True, bg=C_BLUE, fg=FG_WHITE)
        W(ws, row, 3, gt['total'], bold=True, bg=C_BLUE, fg=FG_WHITE, h='right')
        W(ws, row, 4, '100%',      bold=True, bg=C_BLUE, fg=FG_WHITE, h='center')
        W(ws, row, 5, gt['count'], bold=True, bg=C_BLUE, fg=FG_WHITE, h='center')
        W(ws, row, 6, '',          bold=True, bg=C_BLUE, fg=FG_WHITE)
        row += 1
    row += 1

    # ── Invoice status ───────────────────────────────────────────────────────
    SECT(ws, row, 2, 6, 'INVOICE STATUS')
    row += 1
    HDR(ws, row, ['Status', 'Count', '% of Total', 'Amount (Rs)', 'What it means'], start=2, bg=C_MID)
    row += 1

    total_cnt = s.get('total_invoices', 1) or 1
    for status, cnt_key, note in [
        ('Matched',         'matched',         'Payment received and linked in Zoho Books'),
        ('Paid — Unlinked', 'unlinked',         'Payment received — not mapped to invoice yet'),
        ('Outstanding',     'outstanding',      'No payment received — follow up required'),
        ('Not Applicable',  'not_applicable',   'Zero-value invoices (credit notes / adjustments) — no action needed'),
    ]:
        cnt = s.get(cnt_key, 0)
        amt = round(sum(float(r.get('BCY Amount', 0) or 0)
                        for r in matching if r.get('Status') == status), 2)
        pct = round(cnt / total_cnt * 100, 1)
        m   = {'Matched': (C_GREEN, FG_GREEN), 'Paid — Unlinked': (C_AMBER, FG_AMBER),
               'Outstanding': (C_RED, FG_RED),  'Not Applicable': (C_GRAY, FG_GRAY)}
        bg, fg = m[status]
        W(ws, row, 2, status, bold=True, bg=bg, fg=fg)
        W(ws, row, 3, cnt,                bg=bg, fg=fg, h='center')
        W(ws, row, 4, f'{pct}%',          bg=bg, fg=fg, h='center')
        W(ws, row, 5, amt,                bg=bg, fg=fg, h='right')
        W(ws, row, 6, note, italic=True,  bg=C_GRAY, fg=FG_GRAY)
        row += 1
    row += 1

    # ── P&L Waterfall ────────────────────────────────────────────────────────
    # Derive all figures from invoice_matching and gateway_reco
    gwr       = data.get('gateway_reco', {})
    inv_paid  = [r for r in matching
                 if r.get('Status') in ('Matched', 'Paid — Unlinked')
                 and float(r.get('BCY Amount', 0) or 0) > 0]

    gross_bcy   = round(sum(float(r.get('BCY Amount', 0) or 0) for r in matching
                            if float(r.get('BCY Amount', 0) or 0) > 0), 2)
    total_cgst  = round(sum(float(r.get('CGST', 0) or 0) for r in matching), 2)
    total_sgst  = round(sum(float(r.get('SGST', 0) or 0) for r in matching), 2)
    total_igst  = round(sum(float(r.get('IGST', 0) or 0) for r in matching), 2)
    total_gst   = round(total_cgst + total_sgst + total_igst, 2)
    net_revenue = round(gross_bcy - total_gst, 2)

    outstanding_amt = round(sum(float(r.get('BCY Amount', 0) or 0)
                                for r in matching if r.get('Status') == 'Outstanding'), 2)
    unlinked_amt    = round(sum(float(r.get('BCY Amount', 0) or 0)
                                for r in matching if r.get('Status') == 'Paid — Unlinked'), 2)
    actual_col      = round(net_revenue - outstanding_amt, 2)

    # Gateway fees from stripe + zoho_payments reco data
    stripe_fees  = round(float((gwr.get('stripe', {})
                                .get('summary_box', {})
                                .get('charges', 0)) or 0), 2)
    zp_fees      = round(float((gwr.get('zoho_payments', {})
                                .get('reco', {})
                                .get('stmt_fee', 0)) or 0), 2)
    total_gw_fees = round(stripe_fees + zp_fees, 2)
    net_to_bank   = round(actual_col - total_gw_fees, 2)

    SECT(ws, row, 2, 6, 'REVENUE & COLLECTIONS  —  P&L VIEW', bg='1A237E')
    row += 1
    MRG(ws, row, 2, row, 6,
        'Gross Invoiced (BCY)  →  less GST  →  Net Revenue  →  less Uncollected  '
        '→  Actual Collections  →  less Gateway Fees  →  Net to Bank',
        italic=True, fg=FG_GRAY, bg=C_GRAY, h='left', size=9)
    RH(ws, row, 16)
    row += 1

    def _pl_row(label, amount, indent=False, bold=False,
                bg=C_GRAY, fg=FG_DARK, note='', is_total=False):
        nonlocal row
        prefix = '    ' if indent else ''
        lbl_bg = C_BLUE  if is_total else bg
        lbl_fg = FG_WHITE if is_total else fg
        W(ws, row, 2, f'{prefix}{label}',
          bold=bold or is_total, bg=lbl_bg, fg=lbl_fg)
        W(ws, row, 3, '',  bg=lbl_bg)
        W(ws, row, 4, '',  bg=lbl_bg)
        W(ws, row, 5, round(float(amount), 2),
          bold=bold or is_total, bg=lbl_bg, fg=lbl_fg, h='right')
        W(ws, row, 6, note, italic=True,
          bg=C_GRAY if not is_total else lbl_bg,
          fg=FG_GRAY if not is_total else FG_WHITE, size=9)
        RH(ws, row, 20)
        row += 1

    def _pl_divider():
        nonlocal row
        for c in range(2, 7):
            cell = ws.cell(row=row, column=c)
            cell.fill   = _fill('D0D5E8')
            cell.border = _border()
            cell.value  = ''
        RH(ws, row, 4)
        row += 1

    _pl_row('Gross Invoiced (BCY)',   gross_bcy,
            bold=True, bg=C_LBLUE, fg=FG_BLUE,
            note='All invoices with value > 0, in INR equivalent')
    _pl_row('  less  CGST',          -total_cgst,  indent=True,
            note=f'CGST collected on behalf of government')
    _pl_row('  less  SGST / UTGST',  -total_sgst,  indent=True,
            note=f'SGST / UTGST collected on behalf of government')
    _pl_row('  less  IGST',          -total_igst,  indent=True,
            note=f'IGST collected on behalf of government  (inter-state / exports)')
    _pl_divider()
    _pl_row('Net Revenue (ex-GST)',   net_revenue,
            bold=True, is_total=False, bg='E8EAF6', fg='1A237E',
            note='Taxable value — what actually belongs to the company')
    _pl_divider()
    _pl_row('  less  Outstanding',   -outstanding_amt, indent=True,
            bg=C_RED if outstanding_amt > 0 else C_GRAY,
            fg=FG_RED if outstanding_amt > 0 else FG_DARK,
            note='Invoiced but no payment received yet')
    _pl_row('  less  Paid-Unlinked', -unlinked_amt,    indent=True,
            bg=C_AMBER if unlinked_amt > 0 else C_GRAY,
            fg=FG_AMBER if unlinked_amt > 0 else FG_DARK,
            note='Payment received but not mapped to invoice in Zoho')
    _pl_divider()
    _pl_row('Actual Collections',     actual_col,
            bold=True, is_total=False, bg=C_GREEN, fg=FG_GREEN,
            note='Net revenue actually collected this period')
    _pl_divider()
    if total_gw_fees > 0:
        _pl_row('  less  Stripe Fees',        -stripe_fees,   indent=True,
                note='Stripe processing charges (18% GST on fees not included)')
        _pl_row('  less  Zoho Payments Fees', -zp_fees,       indent=True,
                note='Zoho Payments gateway charges')
        _pl_divider()
    _pl_row('Net to Bank (after fees)', net_to_bank,
            bold=True, is_total=True,
            note='Expected net bank inflow after gateway deductions')
    row += 1

    # ── Currency split ───────────────────────────────────────────────────────
    from collections import defaultdict as _dd
    curr_map = _dd(lambda: {'count': 0, 'bcy': 0.0, 'gst': 0.0})
    for r in matching:
        curr = str(r.get('Currency', 'INR') or 'INR').upper()
        bcy  = float(r.get('BCY Amount', 0) or 0)
        gst  = (float(r.get('CGST', 0) or 0) +
                float(r.get('SGST', 0) or 0) +
                float(r.get('IGST', 0) or 0))
        if bcy > 0:
            curr_map[curr]['count'] += 1
            curr_map[curr]['bcy']   += bcy
            curr_map[curr]['gst']   += gst

    if len(curr_map) > 1:   # only show if multi-currency
        SECT(ws, row, 2, 6, 'CURRENCY BREAKDOWN  (BCY — INR equivalent)', bg='00695C')
        row += 1
        HDR(ws, row,
            ['Currency', 'Invoices', 'Gross BCY (Rs)', 'GST Component (Rs)', 'Net Revenue (Rs)'],
            start=2, bg='00897B')
        row += 1

        for curr in sorted(curr_map.keys(), key=lambda c: -curr_map[c]['bcy']):
            cd       = curr_map[curr]
            net      = round(cd['bcy'] - cd['gst'], 2)
            is_inr   = (curr == 'INR')
            bg_curr  = 'E0F2F1' if is_inr else C_GRAY
            W(ws, row, 2, curr,            bold=True,  bg=bg_curr, fg='00695C', h='center')
            W(ws, row, 3, cd['count'],                 bg=bg_curr, h='center')
            W(ws, row, 4, round(cd['bcy'], 2),         bg=bg_curr, h='right')
            W(ws, row, 5, round(cd['gst'], 2),         bg=bg_curr, h='right')
            W(ws, row, 6, net,                         bg=bg_curr, h='right')
            row += 1

        # Total row
        t_bcy = round(sum(d['bcy'] for d in curr_map.values()), 2)
        t_gst = round(sum(d['gst'] for d in curr_map.values()), 2)
        t_net = round(t_bcy - t_gst, 2)
        t_cnt = sum(d['count'] for d in curr_map.values())
        W(ws, row, 2, 'TOTAL',  bold=True, bg='00695C', fg=FG_WHITE)
        W(ws, row, 3, t_cnt,   bold=True, bg='00695C', fg=FG_WHITE, h='center')
        W(ws, row, 4, t_bcy,   bold=True, bg='00695C', fg=FG_WHITE, h='right')
        W(ws, row, 5, t_gst,   bold=True, bg='00695C', fg=FG_WHITE, h='right')
        W(ws, row, 6, t_net,   bold=True, bg='00695C', fg=FG_WHITE, h='right')
        row += 1


# ══════════════════════════════════════════════════════════════════════════════
# SHEET 2 — INVOICE MATCHING  (11 core cols visible, GST cols grouped/hidden)
# ══════════════════════════════════════════════════════════════════════════════
def sheet_invoice_matching(wb, data):
    ws = wb.create_sheet('Invoice Matching')

    # Core cols (always visible): A–K
    core = ['Invoice No', 'Date', 'Customer', 'Currency',
            'Invoice Amt (Rs)', 'Received (Rs)', 'Diff',
            'Gateway', 'Status', 'Days Overdue', 'Remark']
    # Detail cols (grouped, collapsed): L–P
    detail = ['GST Treatment', 'GSTIN', 'CGST', 'SGST', 'IGST']

    all_cols = core + detail
    SW(ws, [14, 11, 26, 10, 16, 16, 12, 22, 18, 13, 38, 16, 22, 10, 10, 10])

    s = data.get('summary', {})

    # Title
    MRG(ws, 1, 1, 1, len(all_cols),
        f"Invoice Matching — {data.get('period','')}  |  {data.get('company','')}  |  "
        f"Total: {s.get('total_invoices',0)}  Matched: {s.get('matched',0)}  "
        f"Unlinked: {s.get('unlinked',0)}  Outstanding: {s.get('outstanding',0)}  "
        f"Match Rate: {s.get('match_pct',0)}%",
        bold=True, bg=C_DARK, fg=FG_WHITE, h='center', size=11)
    RH(ws, 1, 28)

    HDR(ws, 2, all_cols)

    num_c = {'Invoice Amt (Rs)', 'Received (Rs)', 'CGST', 'SGST', 'IGST'}

    for ri, row in enumerate(data.get('invoice_matching', []), start=3):
        status = row.get('Status', '')
        is_ok  = status == 'Matched'

        # core cols
        W(ws, ri, 1,  row.get('Invoice No', ''))
        W(ws, ri, 2,  row.get('Date', ''))
        W(ws, ri, 3,  row.get('Customer', ''))
        W(ws, ri, 4,  row.get('Currency', ''), h='center')
        W(ws, ri, 5,  row.get('BCY Amount', 0),     h='right')
        W(ws, ri, 6,  row.get('Receipt Amount', 0),  h='right')
        DIFF(ws, ri, 7, row.get('Diff', 0))

        gw   = row.get('Gateway', '—')
        gw_c = GW.get(gw, None)
        if gw_c:
            W(ws, ri, 8, gw, bold=True, bg=gw_c, fg=FG_WHITE, h='center')
        else:
            W(ws, ri, 8, gw, fg=FG_GRAY, h='center')

        STATUS(ws, ri, 9, status)

        days = row.get('Days Overdue', '')
        if isinstance(days, int) and days > 0:
            W(ws, ri, 10, days,
              bold=days > 30,
              bg=C_RED if days > 30 else C_AMBER,
              fg=FG_RED if days > 30 else FG_AMBER,
              h='center')
        else:
            W(ws, ri, 10, '', fg=FG_GRAY, h='center')

        remark = row.get('Remark', '')
        if remark and not is_ok:
            W(ws, ri, 11, remark, italic=True, fg=FG_AMBER, bg=C_AMBER, wrap=True)
        else:
            W(ws, ri, 11, '')

        # detail cols (grouped)
        W(ws, ri, 12, row.get('GST Treatment', ''))
        W(ws, ri, 13, row.get('GSTIN', ''))
        W(ws, ri, 14, row.get('CGST', 0),  h='right')
        W(ws, ri, 15, row.get('SGST', 0),  h='right')
        W(ws, ri, 16, row.get('IGST', 0),  h='right')

    # Group & collapse GST detail columns (L=12 to P=16)
    ws.column_dimensions.group(get_column_letter(12), get_column_letter(16), hidden=True)

    ws.freeze_panes = 'A3'
    ws.auto_filter.ref = f'A2:{get_column_letter(len(all_cols))}2'


# ══════════════════════════════════════════════════════════════════════════════
# SHEET 3 — COLLECTIONS & BANK RECON
# "Did we collect what we should have? Did it land in the bank?"
# ══════════════════════════════════════════════════════════════════════════════

# ══════════════════════════════════════════════════════════════════════════════
# SHEET 3 — COLLECTIONS & BANK RECONCILIATION  (CA format)
# ══════════════════════════════════════════════════════════════════════════════

# ══════════════════════════════════════════════════════════════════════════════
# SHEET 3 — COLLECTIONS & BANK RECONCILIATION  (clean single-table format)
# ══════════════════════════════════════════════════════════════════════════════
def sheet_collections_bank(wb, data):
    ws = wb.create_sheet('Collections & Bank Recon')
    ws.sheet_view.showGridLines = False

    gwr     = data.get('gateway_reco', {})
    period  = data.get('period', '')
    company = data.get('company', '')

    # Column widths: A=label, B-G=numbers, H=note
    SW(ws, [26, 17, 17, 17, 17, 17, 17, 36])

    row = 1
    MRG(ws, row, 1, row, 8,
        f'COLLECTIONS & BANK RECONCILIATION  —  {company}  —  {period}',
        bold=True, bg=C_DARK, fg=FG_WHITE, h='center', size=13)
    RH(ws, row, 34)
    row += 2

    # ── PART A: THE BIG TABLE ─────────────────────────────────────────────
    SECT(ws, row, 1, 8,
         'PART A  —  Did every rupee flow correctly?  '
         '(Statement → Zoho Books → Bank)')
    row += 1
    MRG(ws, row, 1, row, 8,
        'Each row answers two questions: '
        '(1) Did Zoho record the same amount as the gateway statement?  '
        '(2) Did that amount actually arrive in the bank?',
        italic=True, fg=FG_GRAY, bg=C_GRAY, h='left', size=9, wrap=True)
    RH(ws, row, 20)
    row += 1

    HDR(ws, row,
        ['Gateway', 'Statement (Rs)', 'Zoho Books (Rs)',
         'Stmt vs Zoho', 'Bank Received (Rs)', 'Books vs Bank', 'Note'],
        start=1, bg=C_BLUE)
    # 7 cols — span 1 to 8, last col is Note (wide)
    ws.cell(row, 7).value = 'Note'
    ws.cell(row, 7).font  = _font(bold=True, color=FG_WHITE)
    ws.cell(row, 7).fill  = _fill(C_BLUE)
    ws.cell(row, 7).alignment = _align(h='left')
    ws.cell(row, 7).border = _border()
    # merge Note across cols 7-8
    ws.merge_cells(start_row=row, start_column=7,
                   end_row=row,   end_column=8)
    row += 1

    def _verdict(diff, good_label='✓  Reconciled', threshold=1):
        dv = float(diff or 0)
        if abs(dv) < threshold:
            return good_label, C_GREEN, FG_GREEN
        elif dv > 0:
            return f'Gap  Rs {dv:,.0f}', C_RED, FG_RED
        else:
            return f'Gap  Rs {abs(dv):,.0f}', C_RED, FG_RED

    def _gw_row(gw_name, stmt, zoho, bank, note, gw_color):
        nonlocal row
        stmt_v  = float(stmt  or 0)
        zoho_v  = float(zoho  or 0)
        bank_v  = float(bank  or 0)

        sz_diff  = round(stmt_v - zoho_v, 2)
        bk_diff  = round(zoho_v - bank_v, 2)

        sz_lbl, sz_bg, sz_fg = _verdict(sz_diff)
        bk_lbl, bk_bg, bk_fg = _verdict(bk_diff)

        RH(ws, row, 24)
        W(ws, row, 1, gw_name, bold=True, bg=gw_color, fg=FG_WHITE)
        W(ws, row, 2, round(stmt_v, 2) if stmt_v else '—',
          bg=C_GRAY, h='right')
        W(ws, row, 3, round(zoho_v, 2), bg=C_GRAY, h='right')
        W(ws, row, 4, sz_lbl, bold=True, bg=sz_bg, fg=sz_fg, h='center')
        W(ws, row, 5, round(bank_v, 2) if bank_v else '—',
          bg=C_GRAY, h='right')
        if bank_v:
            W(ws, row, 6, bk_lbl, bold=True, bg=bk_bg, fg=bk_fg, h='center')
        else:
            W(ws, row, 6, 'Upload bank stmt', italic=True, fg=FG_GRAY, bg=C_GRAY, h='center')
        ws.merge_cells(start_row=row, start_column=7,
                       end_row=row,   end_column=8)
        cell = ws.cell(row=row, column=7, value=note)
        cell.font      = _font(italic=True, color=FG_GRAY, size=9)
        cell.alignment = _align(h='left', wrap=True)
        cell.border    = _border()
        cell.fill      = _fill(C_GRAY)
        row += 1

    # ── Pull data from gateway_reco ───────────────────────────────────────
    st_data = gwr.get('stripe',        {})
    pp_data = gwr.get('phonepe',       {})
    zp_data = gwr.get('zoho_payments', {})
    cf_data = gwr.get('cashfree',      {})
    bd      = gwr.get('bank_detail',   data.get('bank_summary', {}))

    # Stripe
    if st_data:
        ct      = st_data.get('currency_table', [])
        sb      = st_data.get('summary_box', {})
        stmt_st = sum(r['inr_statement'] for r in ct)
        zoho_st = sum(r['inr_books']     for r in ct)
        bank_st = float(sb.get('received_in_kotak', 0))
        sz_diff = round(stmt_st - zoho_st, 2)

        # Build concise note
        dsum    = st_data.get('diff_summary', [])
        note_parts = []
        for d in dsum:
            if 'Zoho'      in d['type']:
                note_parts.append(f'{d["count"]} txn(s) missing in Zoho  Rs {d["total"]:,.0f} [{d["currency"]}]')
            elif 'Statement' in d['type']:
                note_parts.append(f'{d["count"]} txn(s) missing in Stmt  Rs {d["total"]:,.0f} [{d["currency"]}]')
            elif 'FX'       in d['type']:
                note_parts.append(f'FX rate diff  Rs {abs(d["total"]):,.0f} [{d["currency"]}]')
        bk_diff = round(zoho_st - bank_st, 2)
        if abs(bk_diff) > 1:
            note_parts.append(f'Bank diff Rs {abs(bk_diff):,.0f} — likely FX settlement timing')
        note_st = '  |  '.join(note_parts) if note_parts else 'See detail below'

        _gw_row('Stripe', stmt_st, zoho_st, bank_st, note_st, '635BFF')

    # PhonePe
    if pp_data:
        sb      = pp_data.get('summary_box', {})
        modes   = pp_data.get('mode_table', [])
        stmt_pp = sum(r['completed'] for r in modes)
        zoho_pp = float(sb.get('customer_payments', 0))
        bank_pp = float(sb.get('received_in_kotak', 0))
        bk_diff = round(stmt_pp - bank_pp, 2)
        note_pp = (f'Bank diff Rs {abs(bk_diff):,.0f} — likely payout timing / pending settlement'
                   if abs(bk_diff) > 1 else 'Fully reconciled')
        _gw_row('PhonePe', stmt_pp, zoho_pp, bank_pp, note_pp, '5C0DAC')

    # Zoho Payments
    if zp_data:
        reco    = zp_data.get('reco', {})
        sb      = zp_data.get('summary_box', {})
        stmt_zp = float(reco.get('stmt_gross', 0))
        zoho_zp = float(reco.get('zoho_gross', 0))
        bank_zp = float(sb.get('received_in_kotak', 0))
        fee_zp  = float(reco.get('stmt_fee', 0))
        note_zp_parts = []
        if abs(float(reco.get('gross_diff', 0))) > 1:
            note_zp_parts.append(f'Stmt vs Zoho diff Rs {abs(reco["gross_diff"]):,.0f}')
        if fee_zp > 0:
            note_zp_parts.append(f'Gateway charges Rs {fee_zp:,.0f} — not yet booked in Zoho')
        note_zp = '  |  '.join(note_zp_parts) if note_zp_parts else 'Fully reconciled'
        _gw_row('Zoho Payments', stmt_zp, zoho_zp, bank_zp, note_zp, 'E8611A')

    # Cashfree
    if cf_data:
        sb      = cf_data.get('summary_box', {})
        stmt_cf = float(cf_data.get('stmt_total', 0))
        zoho_cf = float(cf_data.get('zoho_total', 0))
        bank_cf = float(sb.get('received_in_kotak', 0))
        diff_cf = cf_data.get('diff', 0)
        note_cf = (f'Rs {abs(diff_cf):,.0f} collected by Cashfree not recorded in Zoho — '
                   f'manual entry needed'
                   if abs(float(diff_cf)) > 1 else 'Fully reconciled')
        _gw_row('Cashfree', stmt_cf, zoho_cf, bank_cf, note_cf, '1565C0')

    # Grand total row
    gs = data.get('gateway_summaries', [])
    ps = data.get('payment_summary',   {})
    total_zoho = float(ps.get('total_collected', 0) or 0)
    total_bank = sum(
        float(r.get('amount', 0))
        for r in (bd.get('rows') or [])
        if r.get('label', r.get('particulars', '')) in
           ('Stripe', 'PhonePe', 'Zoho Payments', 'Cashfree')
    )
    total_stmt = sum(float(g.get('stmt_receipts', 0) or 0)
                     for g in gs if g.get('has_statement'))

    W(ws, row, 1, 'TOTAL', bold=True, bg=C_BLUE, fg=FG_WHITE)
    W(ws, row, 2, round(total_stmt, 2), bold=True, bg=C_BLUE, fg=FG_WHITE, h='right')
    W(ws, row, 3, round(total_zoho, 2), bold=True, bg=C_BLUE, fg=FG_WHITE, h='right')
    W(ws, row, 4, '', bg=C_BLUE)
    W(ws, row, 5, round(total_bank, 2) if total_bank else '—',
      bold=True, bg=C_BLUE, fg=FG_WHITE, h='right')
    W(ws, row, 6, '', bg=C_BLUE)
    ws.merge_cells(start_row=row, start_column=7, end_row=row, end_column=8)
    ws.cell(row=row, column=7).fill   = _fill(C_BLUE)
    ws.cell(row=row, column=7).border = _border()
    row += 2

    # ── PROBABLE MATCHES (cross-sheet insight) ──────────────────────────
    prob = data.get('probable_matches', [])
    if prob:
        SECT(ws, row, 1, 8,
             '⚡  PROBABLE MATCH DETECTED  —  Gateway gap likely = Outstanding invoice')
        row += 1
        MRG(ws, row, 1, row, 8,
            'These transactions appear in the gateway statement but are missing in Zoho Books '
            '— and an invoice of the same amount is outstanding. Almost certainly the same '
            'transaction. Action required.',
            italic=True, fg=FG_RED, bg='FFF0F0', h='left', size=9, wrap=True)
        RH(ws, row, 28)
        row += 1

        for pm in prob:
            # Gateway side
            RH(ws, row, 22)
            W(ws, row, 1, f"  {pm['gateway']} — {pm.get('txn_date','')[:10]}",
              bold=True, bg=C_RED, fg=FG_RED)
            W(ws, row, 2, f"{pm['txn_currency']} {pm['txn_fc']}",
              bg=C_RED, fg=FG_RED, h='center')
            W(ws, row, 3, round(pm['txn_inr'], 2),
              bg=C_RED, fg=FG_RED, h='right')
            MRG(ws, row, 4, row, 5, 'Collected by gateway — NOT in Zoho Books',
                bold=True, bg=C_RED, fg=FG_RED, h='center')
            W(ws, row, 6, '', bg=C_RED)
            W(ws, row, 7, '', bg=C_RED)
            W(ws, row, 8, '', bg=C_RED)
            row += 1

            # Invoice side
            RH(ws, row, 22)
            W(ws, row, 1, f"  Invoice: {pm['inv_number']}",
              bold=True, bg=C_AMBER, fg=FG_AMBER)
            W(ws, row, 2, str(pm['inv_customer'])[:22],
              bg=C_AMBER, fg=FG_AMBER)
            W(ws, row, 3, round(pm['inv_amount'], 2),
              bg=C_AMBER, fg=FG_AMBER, h='right')
            MRG(ws, row, 4, row, 5, 'Invoiced — no payment recorded in Zoho',
                bold=True, bg=C_AMBER, fg=FG_AMBER, h='center')
            diff_v = pm.get('diff', 0)
            W(ws, row, 6,
              f"Rs {diff_v:,.0f} FX diff" if diff_v > 1 else '✓ Exact match',
              bg=C_AMBER, fg=FG_AMBER, h='center')
            W(ws, row, 7, '', bg=C_AMBER)
            W(ws, row, 8, '', bg=C_AMBER)
            row += 1

            # Action
            RH(ws, row, 32)
            MRG(ws, row, 1, row, 8,
                f"  ➜  {pm['action']}",
                bold=True, fg='166534', bg='DCFCE7', h='left', wrap=True)
            row += 1
            row += 1   # spacer between matches

        row += 1

    # ── PART B: EXCEPTIONS ONLY ───────────────────────────────────────────
    # Only show if there are actual problems to explain
    has_stripe_diff = st_data and any(d for d in st_data.get('diff_detail', []))
    has_cf_diff     = cf_data and cf_data.get('diff_details')

    if has_stripe_diff or has_cf_diff:
        SECT(ws, row, 1, 8,
             'PART B  —  Exceptions  (transactions that need attention)')
        row += 1
        MRG(ws, row, 1, row, 8,
            'Only gaps are shown here. Fully reconciled amounts are not repeated.',
            italic=True, fg=FG_GRAY, bg=C_GRAY, h='left', size=9)
        RH(ws, row, 18)
        row += 1

        # Stripe exceptions
        if has_stripe_diff:
            MRG(ws, row, 1, row, 8, '  STRIPE — Transaction Exceptions',
                bold=True, bg='635BFF', fg=FG_WHITE)
            RH(ws, row, 22)
            row += 1
            HDR(ws, row,
                ['Date', 'Currency', 'FC Amt', 'INR per Stmt',
                 'INR per Books', 'Customer', 'Invoice No.', 'Remark'],
                bg=C_MID)
            row += 1
            for d in st_data.get('diff_detail', []):
                rem  = d.get('remark', '')
                bg   = C_RED   if 'Zoho' in rem else C_AMBER
                fg   = FG_RED  if bg == C_RED   else FG_AMBER
                W(ws, row, 1, d.get('date', ''),         bg=bg, fg=fg)
                W(ws, row, 2, d.get('currency', ''),     bg=bg, fg=fg, h='center')
                W(ws, row, 3, float(d.get('fc', 0) or 0) or '', bg=bg, fg=fg, h='right')
                W(ws, row, 4, float(d.get('inr_stmt',  0) or 0) or '',
                  bg=bg, fg=fg, h='right')
                W(ws, row, 5, float(d.get('inr_books', 0) or 0) or '',
                  bg=bg, fg=fg, h='right')
                W(ws, row, 6, d.get('customer', ''),     bg=bg, fg=fg)
                W(ws, row, 7, d.get('invoice',  ''),     bg=bg, fg=fg)
                W(ws, row, 8, rem,                        bg=bg, fg=fg, wrap=True)
                RH(ws, row, 22)
                row += 1
            row += 1

        # Cashfree exceptions
        if has_cf_diff:
            MRG(ws, row, 1, row, 8, '  CASHFREE — Transaction Exceptions',
                bold=True, bg='1565C0', fg=FG_WHITE)
            RH(ws, row, 22)
            row += 1
            HDR(ws, row,
                ['Order ID', 'Amount (Rs)', 'Mode', 'Remark', '', '', '', ''],
                bg=C_MID)
            row += 1
            for d in cf_data.get('diff_details', []):
                bg  = C_RED
                fg  = FG_RED
                W(ws, row, 1, d.get('order_id', ''),          bg=bg, fg=fg)
                W(ws, row, 2, round(float(d.get('amount', 0)), 2),
                  bg=bg, fg=fg, h='right')
                W(ws, row, 3, d.get('mode', ''),               bg=bg, fg=fg, h='center')
                MRG(ws, row, 4, row, 8, d.get('remark', ''),
                    bg=bg, fg=fg, wrap=True)
                RH(ws, row, 22)
                row += 1
            row += 1

    # ── PART C: BANK RECEIPTS SUMMARY ────────────────────────────────────
    if bd and bd.get('rows'):
        SECT(ws, row, 1, 8, 'PART C  —  Kotak Bank Receipts Summary')
        row += 1
        HDR(ws, row,
            ['Source', 'Amount (Rs)', 'Entries',
             '', '', '', '', ''],
            bg=C_MID)
        row += 1

        bk_colors = {
            'Stripe':        'E8EAF6',
            'PhonePe':       'EDE7F6',
            'Zoho Payments': 'FFF3E0',
            'Cashfree':      'E3F2FD',
            'FD Maturity':   'F1F8E9',
            'Sweep IN':      'FAFAFA',
            'UPI / Other':   C_GRAY,
        }
        for br in bd.get('rows', []):
            lbl = br.get('label', br.get('particulars', ''))
            amt = float(br.get('amount', 0))
            cnt = br.get('entries', '')
            bg  = bk_colors.get(lbl, C_GRAY)
            W(ws, row, 1, lbl,           bold=True, bg=bg)
            W(ws, row, 2, round(amt, 2),            bg=bg, h='right')
            W(ws, row, 3, cnt,                      bg=bg, h='center')
            for ci in range(4, 9):
                c = ws.cell(row=row, column=ci)
                c.fill = _fill(bg); c.border = _border()
            row += 1

        # Total
        t_amt = float(bd.get('total', bd.get('total_credits', 0)))
        t_cnt = bd.get('total_entries', '')
        W(ws, row, 1, 'TOTAL',          bold=True, bg=C_BLUE, fg=FG_WHITE)
        W(ws, row, 2, round(t_amt, 2),  bold=True, bg=C_BLUE, fg=FG_WHITE, h='right')
        W(ws, row, 3, t_cnt,            bold=True, bg=C_BLUE, fg=FG_WHITE, h='center')
        for ci in range(4, 9):
            c = ws.cell(row=row, column=ci)
            c.fill = _fill(C_BLUE); c.border = _border()

    # ── PART D: CARRY-FORWARD EXCEPTIONS ─────────────────────────────────
    cf_exceptions = data.get('carry_forward_exceptions', [])
    if cf_exceptions:
        row += 1
        SECT(ws, row, 1, 8,
             f'PART D  —  Carry-Forward Exceptions  '
             f'({len(cf_exceptions)} unresolved from prior period(s))',
             bg='7B1FA2')
        row += 1
        MRG(ws, row, 1, row, 8,
            'These exceptions were not resolved in the previous run(s). '
            'Items marked in dark red have been pending for 2+ months and require immediate escalation.',
            italic=True, fg='7B1FA2', bg='F3E5F5', h='left', size=9, wrap=True)
        RH(ws, row, 20)
        row += 1

        # Group by gateway
        from collections import defaultdict as _dd
        by_gw = _dd(list)
        for exc in cf_exceptions:
            by_gw[exc.get('gateway', 'Unknown')].append(exc)

        GW_CF = {'Stripe': '635BFF', 'Cashfree': '1565C0',
                 'PhonePe': '5C0DAC', 'Zoho Payments': 'E8611A'}

        for gw_name, gw_excs in by_gw.items():
            gw_color = GW_CF.get(gw_name, C_BLUE)
            MRG(ws, row, 1, row, 8,
                f'  {gw_name}  —  {len(gw_excs)} exception(s)',
                bold=True, bg=gw_color, fg=FG_WHITE)
            RH(ws, row, 22)
            row += 1

            HDR(ws, row,
                ['First Seen', 'Months Pending', 'Currency', 'Amount (Rs)',
                 'Customer', 'Invoice / Order ID', 'Remark', 'Status'],
                bg=C_MID)
            row += 1

            for exc in sorted(gw_excs, key=lambda x: -int(x.get('months_pending', 1))):
                months = int(exc.get('months_pending', 1))
                # Escalating colours: 1 month = amber, 2+ months = red
                bg  = 'FFEBEE' if months >= 2 else C_AMBER
                fg  = FG_RED   if months >= 2 else FG_AMBER
                age_label = (f'⚠ {months} months' if months >= 2
                             else f'{months} month')

                W(ws, row, 1, exc.get('first_seen_period', ''),  bg=bg, fg=fg)
                W(ws, row, 2, age_label, bold=months >= 2, bg=bg, fg=fg, h='center')
                W(ws, row, 3, exc.get('currency', 'INR'),        bg=bg, fg=fg, h='center')
                W(ws, row, 4,
                  round(float(exc.get('amount_inr', 0) or 0), 2),
                  bg=bg, fg=fg, h='right')
                W(ws, row, 5, exc.get('customer', ''),           bg=bg, fg=fg)
                W(ws, row, 6, exc.get('invoice_no', ''),         bg=bg, fg=fg)
                W(ws, row, 7, exc.get('remark', ''),
                  italic=True, bg=bg, fg=fg, wrap=True)
                W(ws, row, 8, 'ESCALATE' if months >= 2 else 'Review',
                  bold=months >= 2, bg=bg, fg=fg, h='center')
                RH(ws, row, 22)
                row += 1
            row += 1

        # Carry-forward summary totals
        total_cf_amt = round(sum(float(e.get('amount_inr', 0) or 0)
                                 for e in cf_exceptions), 2)
        escalate_cnt = sum(1 for e in cf_exceptions
                           if int(e.get('months_pending', 1)) >= 2)
        W(ws, row, 1, 'TOTAL CARRY-FORWARD AT RISK',
          bold=True, bg='7B1FA2', fg=FG_WHITE)
        W(ws, row, 2, f'{len(cf_exceptions)} exceptions',
          bold=True, bg='7B1FA2', fg=FG_WHITE, h='center')
        W(ws, row, 3, '', bg='7B1FA2')
        W(ws, row, 4, total_cf_amt,
          bold=True, bg='7B1FA2', fg=FG_WHITE, h='right')
        MRG(ws, row, 5, row, 7,
            f'{escalate_cnt} item(s) pending 2+ months — immediate action required',
            bold=True, bg='7B1FA2', fg=FG_WHITE, h='left')
        W(ws, row, 8, '', bg='7B1FA2')
        row += 1

    ws.freeze_panes = 'A3'


def sheet_action_items(wb, data):
    ws = wb.create_sheet('Action Items')
    SW(ws, [14, 11, 26, 16, 16, 13, 24, 36])

    all_rows    = data.get('invoice_matching', [])
    outstanding = [r for r in all_rows if r.get('Status') == 'Outstanding'
                   and float(r.get('BCY Amount', 0) or 0) > 0]
    unlinked    = [r for r in all_rows if r.get('Status') == 'Paid — Unlinked'
                   and float(r.get('BCY Amount', 0) or 0) > 0]
    total_exc   = len(outstanding) + len(unlinked)

    MRG(ws, 1, 1, 1, 8,
        f"Action Items  —  {data.get('period','')}  |  {data.get('company','')}  "
        f"|  {total_exc} item(s) need attention",
        bold=True, bg=C_DARK, fg=FG_WHITE, h='center', size=12)
    RH(ws, 1, 28)

    MRG(ws, 2, 1, 2, 8,
        'This sheet contains only invoices that require action. '
        'Matched invoices are not shown here.',
        italic=True, fg=FG_GRAY, bg='FFFDE7', h='left', size=9)
    RH(ws, 2, 18)

    COLS = ['Invoice No', 'Date', 'Customer', 'Invoice (Rs)',
            'Received (Rs)', 'Days Overdue', 'Action Required', 'Remark']

    def _section(title, rows, bg_h):
        nonlocal row
        if not rows: return
        total_val = round(sum(float(r.get('BCY Amount',0) or 0) for r in rows), 2)
        SECT(ws, row, 1, 8,
             f'{title}  —  {len(rows)} invoice{"s" if len(rows)>1 else ""}  '
             f'|  Rs {total_val:,.0f} at risk',
             bg=bg_h)
        row += 1
        HDR(ws, row, COLS, bg=bg_h)
        row += 1
        for r_row in rows:
            days = r_row.get('Days Overdue', '')
            W(ws, row, 1, r_row.get('Invoice No', ''))
            W(ws, row, 2, r_row.get('Date', ''))
            W(ws, row, 3, r_row.get('Customer', ''))
            W(ws, row, 4, r_row.get('BCY Amount', 0),     h='right')
            W(ws, row, 5, r_row.get('Receipt Amount', 0), h='right')
            if isinstance(days, int) and days > 0:
                W(ws, row, 6, days,
                  bold=days > 30,
                  bg=C_RED if days > 30 else C_AMBER,
                  fg=FG_RED if days > 30 else FG_AMBER,
                  h='center')
            else:
                W(ws, row, 6, '', h='center')
            if r_row.get('Status') == 'Outstanding':
                action = ('URGENT — Send payment reminder' if isinstance(days,int) and days > 30
                          else 'Follow up with customer')
            else:
                action = 'Link payment to invoice in Zoho Books'
            W(ws, row, 7, action, bold=True,
              bg=C_RED if 'URGENT' in action else C_AMBER,
              fg=FG_RED if 'URGENT' in action else FG_AMBER)
            W(ws, row, 8, r_row.get('Remark', ''), italic=True, fg=FG_GRAY, bg=C_GRAY, wrap=True)
            RH(ws, row, 26)
            row += 1
        row += 1

    row = 4

    # ── Carry-forward section ─────────────────────────────────────────────
    cf_exceptions = data.get('carry_forward_exceptions', [])
    if cf_exceptions:
        total_cf_amt  = round(sum(float(e.get('amount_inr', 0) or 0)
                                  for e in cf_exceptions), 2)
        escalate_list = [e for e in cf_exceptions
                         if int(e.get('months_pending', 1)) >= 2]
        new_cf_list   = [e for e in cf_exceptions
                         if int(e.get('months_pending', 1)) < 2]

        SECT(ws, row, 1, 8,
             f'CARRY-FORWARD EXCEPTIONS  —  {len(cf_exceptions)} unresolved  '
             f'|  Rs {total_cf_amt:,.0f} at risk',
             bg='7B1FA2')
        row += 1
        MRG(ws, row, 1, row, 8,
            'These exceptions were not resolved in a prior period. '
            'Sorted by age — oldest first. Resolve immediately to avoid booking errors.',
            italic=True, fg='7B1FA2', bg='F3E5F5', h='left', size=9, wrap=True)
        RH(ws, row, 18)
        row += 1

        CF_COLS = ['Gateway', 'First Seen', 'Months Pending', 'Amount (Rs)',
                   'Customer', 'Invoice / Order ID', 'Remark', 'Action Required']
        HDR(ws, row, CF_COLS, bg='6A1B9A')
        row += 1

        for exc in (sorted(escalate_list, key=lambda x: -int(x.get('months_pending', 1)))
                    + new_cf_list):
            months = int(exc.get('months_pending', 1))
            bg  = 'FFEBEE' if months >= 2 else C_AMBER
            fg  = FG_RED   if months >= 2 else FG_AMBER
            action = (f'ESCALATE — unresolved for {months} months. '
                      f'Investigate and book in Zoho immediately.'
                      if months >= 2
                      else 'Review — first carry-forward. Verify and book in Zoho.')
            W(ws, row, 1, exc.get('gateway', ''),           bold=True, bg=bg, fg=fg)
            W(ws, row, 2, exc.get('first_seen_period', ''),            bg=bg, fg=fg)
            W(ws, row, 3, f'{months} month(s)', bold=months >= 2,      bg=bg, fg=fg, h='center')
            W(ws, row, 4,
              round(float(exc.get('amount_inr', 0) or 0), 2),           bg=bg, fg=fg, h='right')
            W(ws, row, 5, exc.get('customer', ''),                      bg=bg, fg=fg)
            W(ws, row, 6, exc.get('invoice_no', ''),                    bg=bg, fg=fg)
            W(ws, row, 7, exc.get('remark', ''),    italic=True,        bg=bg, fg=fg, wrap=True)
            W(ws, row, 8, action, bold=months >= 2,                     bg=bg, fg=fg, wrap=True)
            RH(ws, row, 28)
            row += 1
        row += 1

    _section('OUTSTANDING — No Payment Received', outstanding, 'B71C1C')
    _section('PAID BUT NOT LINKED — Map to Invoice', unlinked,  'E65100')

    # Summary box at bottom
    if row > 4:
        row += 1
        SECT(ws, row, 1, 8, 'SUMMARY OF REQUIRED ACTIONS')
        row += 1
        HDR(ws, row, ['Category', 'Count', 'Amount at Risk (Rs)', 'Action', '', '', '', ''], bg=C_MID)
        row += 1
        o_amt = round(sum(float(r.get('BCY Amount',0) or 0) for r in outstanding), 2)
        u_amt = round(sum(float(r.get('BCY Amount',0) or 0) for r in unlinked), 2)
        for label, cnt, amt, bg, fg, action in [
            ('Outstanding',     len(outstanding), o_amt, C_RED,   FG_RED,
             'Contact customers — send reminders / escalate'),
            ('Paid — Unlinked', len(unlinked),    u_amt, C_AMBER, FG_AMBER,
             'Open Zoho Books — link payment to correct invoice'),
        ]:
            W(ws, row, 1, label,  bold=True, bg=bg, fg=fg)
            W(ws, row, 2, cnt,    bold=True, bg=bg, fg=fg, h='center')
            W(ws, row, 3, amt,    bold=True, bg=bg, fg=fg, h='right')
            MRG(ws, row, 4, row, 8, action, italic=True, fg=FG_GRAY, bg=C_GRAY, h='left')
            row += 1

    ws.freeze_panes = 'A3'


# ══════════════════════════════════════════════════════════════════════════════
# MASTER EXPORT
# ══════════════════════════════════════════════════════════════════════════════
def generate_report(data: dict) -> bytes:
    wb = Workbook()
    wb.remove(wb.active)

    sheet_exec_summary(wb, data)           # 0 — CFO/auditor one-pager (NEW)
    sheet_summary(wb, data)                # 1 — KPIs + gateway + invoice status
    sheet_invoice_matching(wb, data)       # 2 — Full matching, GST cols collapsed
    sheet_collections_bank(wb, data)       # 3 — Did money flow correctly?
    sheet_action_items(wb, data)           # 4 — What needs to be done

    buf = io.BytesIO()
    wb.save(buf)
    buf.seek(0)
    logger.info("Report generated")
    return buf.read()
