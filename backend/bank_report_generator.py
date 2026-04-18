"""
Bank Reconciliation Report Generator
Produces a styled Excel report with Summary, Matched, Review, Unmatched sheets.
"""

import io
import logging
from datetime import datetime
from typing import Dict
import pandas as pd
from openpyxl import Workbook
from openpyxl.styles import (Font, PatternFill, Alignment, Border, Side,
                              numbers)
from openpyxl.utils import get_column_letter

logger = logging.getLogger(__name__)

# ── Colors ──────────────────────────────────────────────────────────────────
NAVY      = '1F4E79'
WHITE     = 'FFFFFF'
GREEN     = '166534'
GREEN_BG  = 'DCFCE7'
AMBER     = 'B45309'
AMBER_BG  = 'FEF9C3'
RED       = 'B91C1C'
RED_BG    = 'FEE2E2'
BLUE      = '1D4ED8'
BLUE_BG   = 'DBEAFE'
GREY_BG   = 'F8FAFC'
LIGHT_BG  = 'EFF6FF'
ALT_BG    = 'F1F5F9'

def _thin():
    s = Side(style='thin', color='D1D5DB')
    return Border(left=s, right=s, top=s, bottom=s)

def _med():
    s = Side(style='medium', color=NAVY)
    return Border(left=s, right=s, top=s, bottom=s)

def _hdr_cell(ws, row, col, value, bg=NAVY, fg=WHITE, size=10, bold=True, center=True):
    c = ws.cell(row, col, value)
    c.font = Font(bold=bold, size=size, color=fg, name='Calibri')
    c.fill = PatternFill('solid', fgColor=bg)
    c.alignment = Alignment(horizontal='center' if center else 'left',
                             vertical='center', wrap_text=True)
    c.border = _thin()
    return c

def _data_cell(ws, row, col, value, bg=WHITE, fg='374151', bold=False,
               number_fmt=None, center=True):
    c = ws.cell(row, col, value)
    c.font = Font(size=9, color=fg, bold=bold, name='Calibri')
    c.fill = PatternFill('solid', fgColor=bg)
    c.alignment = Alignment(horizontal='center' if center else 'left',
                             vertical='center', wrap_text=False)
    c.border = _thin()
    if number_fmt:
        c.number_format = number_fmt
    return c


def generate_bank_excel_report(results_df: pd.DataFrame, summary: Dict,
                                 bank_filename: str = '', erp_filename: str = '',
                                 uncat_filename: str = '',
                                 cfr_narrative: str = '',
                                 ai_classifications: list = None) -> bytes:
    # Ensure results_df has required columns even if empty
    required_cols = ['Status','Bank_Date','ERP_Date','Bank_Description','ERP_Description',
                     'Bank_Ref','Direction','Bank_Amount','ERP_Amount','Difference',
                     'Match_Type','Match_Method','Confidence_Pct','CA_Action']
    if results_df.empty or 'Status' not in results_df.columns:
        results_df = pd.DataFrame(columns=required_cols)

    wb = Workbook()
    wb.remove(wb.active)

    # Sheet 1 — Executive Summary (CFO-ready, always first)
    _create_exec_summary_sheet(wb, summary, cfr_narrative)

    _create_summary_sheet(wb, summary, bank_filename, erp_filename, uncat_filename,
                          cfr_narrative=cfr_narrative)

    # Sheet 2 — Matched (includes high-confidence + review-flagged + ActivMoney)
    matched_mask = (results_df['Status'] == 'Matched') | (results_df['Status'] == 'Matched (Review)')
    am_mask_sheet = results_df['Status'] == 'ActivMoney Auto-Reconciled'
    _create_matched_sheet(wb, results_df, matched_mask, am_mask_sheet)

    # Sheet 3 — Action Required (Unmatched Bank + Unmatched ERP in one sheet)
    _create_action_sheet(wb, results_df)

    # Sheet 4 — ActivMoney (last, internal entries, no action needed)
    _create_results_sheet(wb, results_df, 'ActivMoney (Internal)',
                          results_df['Status'] == 'ActivMoney Auto-Reconciled',
                          'ActivMoney FD liquidations — internal bank entries, no ERP posting needed',
                          'EFF6FF', '1D4ED8')

    # Sheet 5 — Missing Transactions Analysis (always added when there are unmatched items)
    _missing = summary.get('missing_transactions', {})
    if _missing and (_missing.get('total_unresolved_items', 0) > 0 or
                     _missing.get('bank_duplicates') or _missing.get('books_duplicates')):
        _create_missing_transactions_sheet(wb, _missing, summary)

    # Sheet 6 — AI Suggestions (only when classifications were generated)
    if ai_classifications:
        _create_ai_sheet(wb, results_df, ai_classifications)

    output = io.BytesIO()
    wb.save(output)
    output.seek(0)
    return output.getvalue()



def _rupee(val) -> str:
    """Format a number as Indian rupee string with commas."""
    if val is None:
        return 'N/A'
    try:
        v = float(val)
        if v < 0:
            return f'-₹{abs(v):,.2f}'
        return f'₹{v:,.2f}'
    except:
        return str(val)


def _recon_section(ws, row_c: int, rs: dict, p_from: str, p_to: str) -> int:
    """
    Write the CA-standard Reconciliation Statement section.
    Returns the next available row after this section.

    rs = summary['recon_statement']  with keys level1, level2
    """
    if not rs:
        return row_c

    TEAL       = '0F4C75'
    TEAL_LT    = 'E8F4FD'
    SLATE      = '374151'

    def _sec_hdr(row, text, bg=TEAL):
        ws.merge_cells(f'A{row}:L{row}')
        c = ws.cell(row, 1, text)
        c.font      = Font(bold=True, size=10, color=WHITE, name='Calibri')
        c.fill      = PatternFill('solid', fgColor=bg)
        c.alignment = Alignment(horizontal='left', vertical='center', indent=1)
        ws.row_dimensions[row].height = 18

    def _sub_hdr(row, text):
        ws.merge_cells(f'A{row}:L{row}')
        c = ws.cell(row, 1, text)
        c.font      = Font(bold=True, size=9, color=WHITE, name='Calibri')
        c.fill      = PatternFill('solid', fgColor='1E5F8C')
        c.alignment = Alignment(horizontal='left', vertical='center', indent=2)
        ws.row_dimensions[row].height = 16

    def _col_hdrs(row, erp_label):
        hdrs = ['Check', '🏦 Bank Statement', erp_label, 'Difference', 'Status']
        widths = [None, None, None, None, None]
        cols   = [1, 3, 5, 8, 10]
        spans  = [(1,2),(3,4),(5,7),(8,9),(10,12)]
        for (c1,c2), txt in zip(spans, hdrs):
            ws.merge_cells(start_row=row, start_column=c1,
                           end_row=row,   end_column=c2)
            c = ws.cell(row, c1, txt)
            c.font      = Font(bold=True, size=9, color=WHITE, name='Calibri')
            c.fill      = PatternFill('solid', fgColor=NAVY)
            c.alignment = Alignment(horizontal='center', vertical='center')
            c.border    = _thin()
        ws.row_dimensions[row].height = 20

    def _data_row(row, label, bank_val, erp_val, diff_val, match, is_amount=True, na=False):
        """Write one check row."""
        if is_amount:
            b_str = _rupee(bank_val)
            e_str = _rupee(erp_val)
            d_str = _rupee(diff_val) if not na else 'N/A'
        else:
            b_str = str(bank_val) if bank_val is not None else 'N/A'
            e_str = str(erp_val)  if erp_val  is not None else 'N/A'
            d_str = (f'+{diff_val}' if diff_val > 0 else str(diff_val)) if not na and diff_val is not None else 'N/A'

        if na or match is None:
            row_bg = 'F0F9FF'
            st_txt = '⬜ N/A'
            d_fg   = SLATE
            st_fg  = SLATE
        elif match:
            row_bg = GREEN_BG
            st_txt = '✅ Balanced'
            d_fg   = GREEN
            st_fg  = GREEN
        else:
            row_bg = RED_BG
            st_txt = f'⚠ Gap'
            d_fg   = RED
            st_fg  = RED

        # Col 1-2: Label
        ws.merge_cells(start_row=row, start_column=1, end_row=row, end_column=2)
        c = ws.cell(row, 1, label)
        c.font      = Font(bold=True, size=9, color=SLATE, name='Calibri')
        c.fill      = PatternFill('solid', fgColor='F8FAFC')
        c.alignment = Alignment(horizontal='left', vertical='center', indent=1)
        c.border    = _thin()

        # Col 3-4: Bank value
        ws.merge_cells(start_row=row, start_column=3, end_row=row, end_column=4)
        c = ws.cell(row, 3, b_str)
        c.font      = Font(size=9, color=SLATE, name='Calibri')
        c.fill      = PatternFill('solid', fgColor=row_bg)
        c.alignment = Alignment(horizontal='center', vertical='center')
        c.border    = _thin()

        # Col 5-7: ERP value
        ws.merge_cells(start_row=row, start_column=5, end_row=row, end_column=7)
        c = ws.cell(row, 5, e_str)
        c.font      = Font(size=9, color=SLATE, name='Calibri')
        c.fill      = PatternFill('solid', fgColor=row_bg)
        c.alignment = Alignment(horizontal='center', vertical='center')
        c.border    = _thin()

        # Col 8-9: Difference
        ws.merge_cells(start_row=row, start_column=8, end_row=row, end_column=9)
        c = ws.cell(row, 8, d_str)
        c.font      = Font(bold=True, size=9, color=d_fg, name='Calibri')
        c.fill      = PatternFill('solid', fgColor=row_bg)
        c.alignment = Alignment(horizontal='center', vertical='center')
        c.border    = _thin()

        # Col 10-12: Status
        ws.merge_cells(start_row=row, start_column=10, end_row=row, end_column=12)
        c = ws.cell(row, 10, st_txt)
        c.font      = Font(bold=True, size=9, color=st_fg, name='Calibri')
        c.fill      = PatternFill('solid', fgColor=row_bg)
        c.alignment = Alignment(horizontal='center', vertical='center')
        c.border    = _thin()

        ws.row_dimensions[row].height = 18

    def _result_row(row, balanced: bool, level: int, note: str = ''):
        ws.merge_cells(f'A{row}:L{row}')
        if balanced:
            txt = f'✅  Level {level} Balanced — all differences accounted for'
            bg, fg = GREEN_BG, GREEN
        else:
            txt = f'⚠  Level {level} has differences{" — " + note if note else ""}'
            bg, fg = AMBER_BG, AMBER
        c = ws.cell(row, 1, txt)
        c.font      = Font(bold=True, size=9, color=fg, name='Calibri')
        c.fill      = PatternFill('solid', fgColor=bg)
        c.alignment = Alignment(horizontal='left', vertical='center', indent=2)
        c.border    = _thin()
        ws.row_dimensions[row].height = 18

    def _spacer(row, h=6):
        ws.row_dimensions[row].height = h

    # ── Section banner ─────────────────────────────────────────────────────
    period_str = f'{p_from} to {p_to}' if p_from and p_to else 'Full Period'
    _sec_hdr(row_c, f'RECONCILIATION STATEMENT   —   {period_str}')
    row_c += 1

    rows_cfg = [
        ('Opening Balance',        'opening_balance',    True),
        ('Deposits — Count',       'deposit_count',      False),
        ('Withdrawals — Count',    'withdrawal_count',   False),
        ('Total Deposits (Cr.)',   'total_deposits',     True),
        ('Total Withdrawals (Dr.)', 'total_withdrawals', True),
        ('Closing Balance',        'closing_balance',    True),
    ]

    # Show Level 2 (Bank vs ERP + Uncategorized) if available, else Level 1 only
    l1 = rs.get('level1', {})
    l2 = rs.get('level2')
    active = l2 if l2 else l1
    if l2:
        _sub_hdr(row_c, 'Bank Statement  vs  ERP Combined (Posted + Uncategorized)')
        row_c += 1
        _col_hdrs(row_c, '📊 ERP Posted + 🗂 Uncategorized')
        row_c += 1
        for label, key, is_amt in rows_cfg:
            chk = active.get(key, {})
            na  = (chk.get('bank') is None or chk.get('erp') is None)
            _data_row(row_c, label,
                      chk.get('bank'), chk.get('erp'), chk.get('diff'),
                      chk.get('match'), is_amount=is_amt, na=na)
            row_c += 1
        _result_row(row_c, active.get('balanced', False), 2,
                    note='remaining gaps need transaction-level review below')
    else:
        _sub_hdr(row_c, 'Bank Statement  vs  ERP Ledger (Posted Entries Only)')
        row_c += 1
        _col_hdrs(row_c, '📊 ERP Ledger')
        row_c += 1
        for label, key, is_amt in rows_cfg:
            chk = active.get(key, {})
            na  = (chk.get('bank') is None or chk.get('erp') is None)
            _data_row(row_c, label,
                      chk.get('bank'), chk.get('erp'), chk.get('diff'),
                      chk.get('match'), is_amount=is_amt, na=na)
            row_c += 1
        l1_balanced = active.get('balanced', False)
        _result_row(row_c, l1_balanced, 1,
                    note='' if l1_balanced else 'no uncategorized file — check transactions manually')

    row_c += 1
    _spacer(row_c); row_c += 1
    return row_c


# ── Summary Sheet ────────────────────────────────────────────────────────────

def _create_exec_summary_sheet(wb, summary: Dict, cfr_narrative: str = ''):
    """
    Sheet 1 — Executive Summary.
    A single-page, boardroom-ready overview: KPIs, risk flags, CA narrative.
    Designed to be the first thing a CFO or auditor sees when opening the report.
    """
    ws = wb.create_sheet(title='Executive Summary')
    ws.sheet_view.showGridLines = False

    # ── Column widths ──────────────────────────────────────────────────────
    for col, w in [(1,3),(2,28),(3,22),(4,22),(5,22),(6,3)]:
        ws.column_dimensions[get_column_letter(col)].width = w
    ws.row_dimensions[1].height = 6

    def _cell(row, col, value='', bg=None, fg=WHITE, bold=False, size=10,
              halign='left', valign='center', wrap=False, border=True, italic=False):
        c = ws.cell(row=row, column=col, value=value)
        c.font      = Font(name='Calibri', size=size, bold=bold, color=fg, italic=italic)
        c.alignment = Alignment(horizontal=halign, vertical=valign, wrap_text=wrap)
        if bg: c.fill = PatternFill('solid', fgColor=bg)
        if border: c.border = _thin()
        return c

    def _merge(r1, c1, r2, c2, value='', bg=None, fg=WHITE, bold=False,
               size=10, halign='left', valign='center', wrap=False, border=True, italic=False):
        ws.merge_cells(start_row=r1, start_column=c1, end_row=r2, end_column=c2)
        return _cell(r1, c1, value, bg, fg, bold, size, halign, valign, wrap, border, italic)

    # ── HEADER BAND ────────────────────────────────────────────────────────
    ws.row_dimensions[2].height = 12
    ws.row_dimensions[3].height = 32
    ws.row_dimensions[4].height = 20
    ws.row_dimensions[5].height = 10

    _merge(2, 2, 2, 5, bg=NAVY, border=False)
    _merge(3, 2, 3, 5, f"Bank Reconciliation — Executive Summary", NAVY, WHITE, True, 18, 'left', 'center')
    _merge(4, 2, 4, 5, bg=NAVY, border=False)

    company = summary.get('company', '') or 'Bank Reconciliation'
    period  = summary.get('period',  '') or ''
    p_from  = summary.get('period_from', '')
    p_to    = summary.get('period_to',   '')
    period_str = f"{p_from} – {p_to}" if p_from and p_to else period
    run_date = datetime.now().strftime('%d %b %Y, %H:%M')

    info_row = 6
    ws.row_dimensions[info_row].height = 16
    _merge(info_row, 2, info_row, 3, f'Company:  {company}',  bg='EFF6FF', fg=NAVY,  bold=False, size=10, halign='left', valign='center')
    _merge(info_row, 4, info_row, 5, f'Period:   {period_str}', bg='EFF6FF', fg=NAVY, bold=False, size=10, halign='left', valign='center')

    ws.row_dimensions[7].height = 6

    # ── KPI CARDS (row 8-11) ───────────────────────────────────────────────
    kpi_row = 8
    ws.row_dimensions[kpi_row].height   = 14
    ws.row_dimensions[kpi_row+1].height = 30
    ws.row_dimensions[kpi_row+2].height = 14
    ws.row_dimensions[kpi_row+3].height = 6

    match_rate  = summary.get('match_rate', 0)
    matched     = summary.get('matched', 0)
    ub          = summary.get('unmatched_bank', 0)
    ue          = summary.get('unmatched_erp',  0)
    closing_bal = summary.get('closing_balance', 0)
    total_dep   = summary.get('bank_total_deposits', 0)
    total_wdr   = summary.get('bank_total_withdrawals', 0)
    dups        = summary.get('duplicates', [])

    rate_color = GREEN if float(match_rate or 0) >= 95 else (AMBER if float(match_rate or 0) >= 80 else RED)
    kpis = [
        ('Match Rate',     f"{match_rate}%",        rate_color,  GREEN_BG if float(match_rate or 0) >= 95 else AMBER_BG),
        ('Matched',        str(matched),             GREEN,       GREEN_BG),
        ('Unmatched Bank', str(ub),                  RED if ub > 0 else GREEN, RED_BG if ub > 0 else GREEN_BG),
        ('Unmatched ERP',  str(ue),                  RED if ue > 0 else GREEN, RED_BG if ue > 0 else GREEN_BG),
    ]
    for i, (label, val, fg_c, bg_c) in enumerate(kpis):
        col = 2 + i
        _cell(kpi_row,   col, label, bg=bg_c, fg='374151', bold=False, size=9,  halign='center')
        _cell(kpi_row+1, col, val,   bg=bg_c, fg=fg_c,     bold=True,  size=20, halign='center')
        _cell(kpi_row+2, col, '',    bg=bg_c, border=True)

    # ── FINANCIALS ROW ────────────────────────────────────────────────────
    fin_row = kpi_row + 4
    ws.row_dimensions[fin_row].height   = 13
    ws.row_dimensions[fin_row+1].height = 18
    ws.row_dimensions[fin_row+2].height = 6
    fin_data = [
        ('Total Deposits',     _rupee(total_dep)),
        ('Total Withdrawals',  _rupee(total_wdr)),
        ('Closing Balance',    _rupee(closing_bal)),
        ('Duplicate Alerts',   str(len(dups)) if dups else '—'),
    ]
    for i, (label, val) in enumerate(fin_data):
        col = 2 + i
        _cell(fin_row,   col, label, bg=GREY_BG, fg='374151', bold=False, size=9,  halign='center')
        _cell(fin_row+1, col, val,   bg=WHITE,   fg=NAVY,     bold=True,  size=11, halign='center')

    # ── RISK FLAGS ────────────────────────────────────────────────────────
    risk_row = fin_row + 3
    ws.row_dimensions[risk_row].height = 14
    _merge(risk_row, 2, risk_row, 5, '  RISK FLAGS', NAVY, WHITE, True, 10)
    risks = []
    if ub > 0:
        risks.append((f'🔴  {ub} bank transaction(s) unmatched — need to be posted in Zoho Books', RED, RED_BG))
    if ue > 0:
        risks.append((f'🟡  {ue} ERP transaction(s) unmatched — verify if payment was executed', AMBER, AMBER_BG))
    if dups:
        dup_amt = sum(d.get('total_excess', 0) for d in dups)
        risks.append((f'⚠️  {len(dups)} potential duplicate payment(s) totalling {_rupee(dup_amt)} — investigate before closing books', RED, RED_BG))
    if float(match_rate or 0) >= 95 and not dups:
        risks.append(('✅  No significant risks identified — reconciliation is clean', GREEN, GREEN_BG))

    for j, (msg, fg_c, bg_c) in enumerate(risks):
        r = risk_row + 1 + j
        ws.row_dimensions[r].height = 18
        _merge(r, 2, r, 5, f'  {msg}', bg_c, fg_c, False, 9, 'left', 'center', wrap=True)

    # ── CFO NARRATIVE ─────────────────────────────────────────────────────
    if cfr_narrative:
        nar_row = risk_row + len(risks) + 2
        ws.row_dimensions[nar_row].height   = 14
        ws.row_dimensions[nar_row+1].height = 72
        _merge(nar_row,   2, nar_row,   5, '  CA / CFO NARRATIVE', NAVY, WHITE, True, 10)
        _merge(nar_row+1, 2, nar_row+1, 5, cfr_narrative, 'FFFDE7', '374151', False, 9,
               'left', 'top', wrap=True)

    # ── FOOTER ────────────────────────────────────────────────────────────
    last_row = ws.max_row + 2
    ws.row_dimensions[last_row].height = 12
    _merge(last_row, 2, last_row, 5,
           f'  Report generated on {run_date} by FinRecon · Simplify Infotech',
           ALT_BG, '94A3B8', False, 8)

    ws.freeze_panes = None


def _create_summary_sheet(wb, summary: Dict, bank_file: str, erp_file: str, uncat_file: str = '',
                          cfr_narrative: str = ''):
    ws = wb.create_sheet('Summary')
    ws.sheet_view.showGridLines = False

    # Row 1 — Company name (big, prominent)
    company = summary.get('company', '') or 'Bank Reconciliation'
    period  = summary.get('period',  '') or ''
    title   = company if not period else f"{company}  —  {period}"

    ws.merge_cells('A1:L1')
    ws['A1'] = title
    ws['A1'].font      = Font(bold=True, size=16, color=WHITE, name='Calibri')
    ws['A1'].fill      = PatternFill('solid', fgColor=NAVY)
    ws['A1'].alignment = Alignment(horizontal='center', vertical='center')
    ws.row_dimensions[1].height = 40

    # Row 2 — Sub-title: Bank Reconciliation + period detail
    ws.merge_cells('A2:L2')
    p_from = summary.get('period_from', '')
    p_to   = summary.get('period_to',   '')
    period_str = f"{p_from} to {p_to}" if p_from and p_to else period
    ws['A2'] = f"Bank Reconciliation Report   |   {period_str}"
    ws['A2'].font      = Font(bold=True, size=10, color=WHITE, name='Calibri')
    ws['A2'].fill      = PatternFill('solid', fgColor='2C5282')
    ws['A2'].alignment = Alignment(horizontal='center', vertical='center')
    ws.row_dimensions[2].height = 22

    # Row 3 — Files used (compact single line)
    ws.merge_cells('A3:L3')
    file_parts = [f"Bank: {bank_file}", f"ERP: {erp_file}"]
    if uncat_file:
        file_parts.append(f"Uncategorized: {uncat_file}")
    file_parts.append(f"Generated: {datetime.now().strftime('%d-%m-%Y %H:%M')}")
    ws['A3'] = '   |   '.join(file_parts)
    ws['A3'].font      = Font(size=9, color='374151', name='Calibri')
    ws['A3'].alignment = Alignment(horizontal='center', vertical='center')
    ws.row_dimensions[3].height = 14

    # Row 4 — Stats line (Bank txns | ERP txns | Match Rate) immediately under file names
    # This is populated later once summary is available — placeholder here, written below.

    # Row 5 — Accent line
    ws.merge_cells('A5:L5')
    ws['A5'].fill = PatternFill('solid', fgColor=NAVY)
    ws.row_dimensions[5].height = 3

    # ── Optional CFO Executive Narrative (rows 6-9 when present) ───────────
    narr_offset = 1  # row 4 is now stats line, everything shifts by 1
    if cfr_narrative:
        ws.merge_cells('A6:L6')
        hc = ws['A6']
        hc.value     = '📋  EXECUTIVE SUMMARY'
        hc.font      = Font(bold=True, size=9, color=WHITE, name='Calibri')
        hc.fill      = PatternFill('solid', fgColor='1E3A5F')
        hc.alignment = Alignment(horizontal='left', vertical='center', indent=1)
        ws.row_dimensions[6].height = 16

        ws.merge_cells('A7:L9')
        nc = ws['A7']
        nc.value     = cfr_narrative
        nc.font      = Font(size=9, color='1F2937', name='Calibri', italic=True)
        nc.fill      = PatternFill('solid', fgColor='EFF6FF')
        nc.alignment = Alignment(horizontal='left', vertical='top',
                                  wrap_text=True, indent=1)
        nc.border    = _thin()
        for r in range(7, 10):
            ws.row_dimensions[r].height = 20
        narr_offset = 4  # 4 rows consumed (6, 7, 8, 9)

    # ── KPI Cards — start row shifts when narrative is present ─────────────
    kpi_r1 = 6  + narr_offset   # label row
    kpi_r2 = 7  + narr_offset   # value row
    tcr_r  = 8  + narr_offset   # Transaction Count Reconciliation header
    col_r  = 9  + narr_offset   # column headers
    row_c  = 10 + narr_offset   # start of dynamic content
    am          = summary.get('activmoney_reconciled', 0)      # bank-side AM only
    am_erp_only = summary.get('activmoney_erp_only', 0)         # ERP-only AM entries
    am_suffix   = f" (+{am} AM)" if am else ""
    uncat_matched = summary.get('uncat_review', 0)
    alg_review    = summary.get('matched_review', 0) - uncat_matched

    kpis = [
        ('Match Rate',        f"{summary.get('match_rate',0)}%",       BLUE,     BLUE_BG),
        ('Fully Matched',     str(summary.get('matched',0)) + am_suffix, GREEN,  GREEN_BG),
        ('Via Uncategorized', str(uncat_matched) if uncat_matched else '—', '0369A1', 'E0F2FE'),
        ('Needs Review',      str(max(alg_review, 0)),                  AMBER,   AMBER_BG),
        ('Unmatched Bank',    str(summary.get('unmatched_bank',0)),      RED,     RED_BG),
        ('Unmatched ERP',     str(summary.get('unmatched_erp',0)),       NAVY,    LIGHT_BG),
    ]
    cols = [1, 3, 5, 7, 9, 11]
    for (label, val, fg, bg), col in zip(kpis, cols):
        ws.merge_cells(start_row=kpi_r1, start_column=col, end_row=kpi_r1, end_column=col+1)
        ws.merge_cells(start_row=kpi_r2, start_column=col, end_row=kpi_r2, end_column=col+1)
        lc = ws.cell(kpi_r1, col, label)
        lc.font = Font(bold=True, size=8, color='374151', name='Calibri')
        lc.fill = PatternFill('solid', fgColor=GREY_BG)
        lc.alignment = Alignment(horizontal='center', vertical='center')
        lc.border = _thin()
        vc = ws.cell(kpi_r2, col, val)
        vc.font = Font(bold=True, size=13, color=fg, name='Calibri')
        vc.fill = PatternFill('solid', fgColor=bg)
        vc.alignment = Alignment(horizontal='center', vertical='center')
        vc.border = _thin()
    ws.row_dimensions[kpi_r1].height = 16
    ws.row_dimensions[kpi_r2].height = 26

    # Row 4 — Stats line (Bank txns | ERP txns | Match Rate) — fixed position under file names
    ws.merge_cells('A4:L4')
    total_b     = summary.get('total_bank_transactions', 0)
    total_e     = summary.get('total_erp_transactions', 0)
    total_uncat = summary.get('uncat_total', 0)
    stat_parts  = [f"Bank: {total_b} txns", f"ERP: {total_e} txns"]
    if total_uncat:
        stat_parts.append(f"Uncategorized: {total_uncat} txns ({summary.get('uncat_matched',0)} matched)")
    stat_parts.append(f"Match Rate: {summary.get('match_rate',0)}%")
    ws['A4'] = '   |   '.join(stat_parts)
    ws['A4'].font      = Font(size=8, color='374151', name='Calibri')
    ws['A4'].alignment = Alignment(horizontal='center', vertical='center')
    ws.row_dimensions[4].height = 13

    # Transaction Count Reconciliation header
    ws.merge_cells(f'A{tcr_r}:L{tcr_r}')
    ws[f'A{tcr_r}'] = 'Transaction Count Reconciliation  —  All rows below must sum to Bank total'
    ws[f'A{tcr_r}'].font      = Font(bold=True, size=9, color=WHITE, name='Calibri')
    ws[f'A{tcr_r}'].fill      = PatternFill('solid', fgColor='374151')
    ws[f'A{tcr_r}'].alignment = Alignment(horizontal='left', vertical='center', indent=1)
    ws.row_dimensions[tcr_r].height = 16

    total_b    = summary.get('total_bank_transactions', 0)
    fm_count   = summary.get('matched', 0)
    uc_count   = uncat_matched
    rv_count   = max(alg_review, 0)
    ub_count   = summary.get('unmatched_bank', 0)
    ue_count   = summary.get('unmatched_erp', 0)
    am_count_v = am   # bank-side AM only (ERP-only AM rows excluded from bank count)
    cat_total  = fm_count + uc_count + rv_count + ub_count + am_count_v
    diff_v     = total_b - cat_total

    # ── Count table: source file rows + breakdown with sub-total ───────────
    def _count_row(r, label, cnt, fg, bg, desc, indent=False):
        lbl = f'    {label}' if indent else label
        _data_cell(ws, r, 1, lbl,  bg=bg, fg=fg, bold=not indent, center=False)
        _data_cell(ws, r, 2, cnt,  bg=bg, fg=fg, bold=not indent)
        ws.merge_cells(start_row=r, start_column=3, end_row=r, end_column=8)
        _data_cell(ws, r, 3, desc, bg=GREY_BG if indent else bg,
                   fg='374151' if indent else fg, center=False, bold=False)
        ws.row_dimensions[r].height = 18

    def _subtotal_row(r, label, cnt, fg='FFFFFF', bg='374151'):
        _data_cell(ws, r, 1, label, bg=bg, fg=fg, bold=True, center=False)
        _data_cell(ws, r, 2, cnt,   bg=bg, fg=fg, bold=True)
        ws.merge_cells(start_row=r, start_column=3, end_row=r, end_column=8)
        _data_cell(ws, r, 3, '', bg=bg)
        ws.row_dimensions[r].height = 16

    def _spacer(r):
        for c in range(1, 9):
            ws.cell(r, c).fill = PatternFill('solid', fgColor='F9FAFB')
        ws.row_dimensions[r].height = 6

    # Column headers
    for ci, h in enumerate(['Category', 'Count', 'Description'], 1):
        _hdr_cell(ws, col_r, ci, h, bg=NAVY)
        if ci == 3:
            ws.merge_cells(start_row=col_r, start_column=3, end_row=col_r, end_column=8)
    ws.row_dimensions[col_r].height = 18

    # ── CA-standard Reconciliation Statement ──────────────────────────────
    rs       = summary.get('recon_statement') or {}
    p_from_s = summary.get('period_from', '')
    p_to_s   = summary.get('period_to',   '')
    if rs:
        row_c = _recon_section(ws, row_c, rs, p_from_s, p_to_s)

    _spacer(row_c); row_c += 1  # spacer before breakdown

    # ── Bank breakdown ───────────────────────────────────────────────────
    _subtotal_row(row_c, 'Bank Transactions Breakdown', '', fg='FFFFFF', bg='1E3A5F')
    row_c += 1

    _count_row(row_c, 'Fully Matched', fm_count, GREEN, GREEN_BG,
               'Exact match by reference / narration / amount / date with ERP ledger')
    row_c += 1

    if uc_count > 0:
        _count_row(row_c, 'Via Uncategorized', uc_count, '0369A1', 'E0F2FE',
                   'Matched using KoinX / uncategorized — in bank but not in ERP ledger')
        row_c += 1

    if rv_count > 0:
        _count_row(row_c, 'Needs Review', rv_count, AMBER, AMBER_BG,
                   'Amount + date match only — low narration confidence, verify manually')
        row_c += 1

    if am_count_v > 0:
        _count_row(row_c, 'ActivMoney (internal)', am_count_v, '374151', GREY_BG,
                   'Kotak ActivMoney FD auto-liquidation — internal bank entry, no ERP posting needed')
        row_c += 1

    matched_sub = fm_count + uc_count + rv_count + am_count_v
    am_lbl = ' + ActivMoney' if am_count_v else ''
    _subtotal_row(row_c,
                  f'Sub-total  (Fully Matched + Via Uncat + Review{am_lbl})',
                  matched_sub, fg='FFFFFF', bg='1A4731')
    row_c += 1

    _count_row(row_c, 'Unmatched Bank', ub_count, RED, RED_BG,
               'Present in bank statement but not found in ERP — needs to be posted in Zoho Books')
    row_c += 1

    if ue_count > 0:
        _count_row(row_c, 'Unmatched ERP', ue_count, NAVY, LIGHT_BG,
                   'Present in ERP but not in bank statement — verify if payment was executed')
        row_c += 1

    _spacer(row_c); row_c += 1

    # Grand total = must equal Bank total
    diff_bg    = GREEN_BG if diff_v == 0 else RED_BG
    diff_fg    = GREEN    if diff_v == 0 else RED
    diff_label = '✅  Balanced — all bank transactions accounted for'                  if diff_v == 0 else                  f'⚠  Difference: {diff_v} — {abs(diff_v)} transaction(s) unaccounted'
    _data_cell(ws, row_c, 1, 'BANK TOTAL  =  Sub-total + Unmatched Bank', bg='1E3A5F', fg=WHITE, bold=True, center=False)
    _data_cell(ws, row_c, 2, cat_total, bg='1E3A5F', fg=WHITE, bold=True)
    ws.merge_cells(start_row=row_c, start_column=3, end_row=row_c, end_column=8)
    _data_cell(ws, row_c, 3, diff_label, bg=diff_bg, fg=diff_fg, bold=True, center=False)
    ws.row_dimensions[row_c].height = 22
    row_c += 1

    # ── Amount Reconciliation ──
    # V3 layout: Bank | ERP | Uncat | Difference (Bank−ERP) | Status | Why the difference
    row_c += 2
    ws.merge_cells(f'A{row_c}:G{row_c}')
    c = ws.cell(row_c, 1, 'Amount Reconciliation')
    c.font = Font(bold=True, size=10, color=WHITE, name='Calibri')
    c.fill = PatternFill('solid', fgColor='374151')
    c.alignment = Alignment(horizontal='left', vertical='center', indent=1)
    ws.row_dimensions[row_c].height = 18
    row_c += 1

    am_amt       = summary.get('activmoney_liquidation_amt', 0)
    bank_dep     = summary.get('bank_adj_deposits', summary.get('bank_total_deposits', 0))
    bank_wdr     = summary.get('bank_total_withdrawals', 0)
    erp_dep      = summary.get('erp_total_deposits', 0)
    erp_wdr      = summary.get('erp_total_withdrawals', 0)
    uncat_dep    = summary.get('uncat_total_deposits', 0)
    uncat_wdr    = summary.get('uncat_total_withdrawals', 0)
    uc_dep_bank  = summary.get('uncat_bank_deposit_amount',    0)  # bank-side amt of KoinX-matched Cr rows
    uc_wdr_bank  = summary.get('uncat_bank_withdrawal_amount', 0)  # bank-side amt of KoinX-matched Dr rows
    ub_dep_amt   = summary.get('unmatched_bank_deposit_amount',    0)
    ub_wdr_amt   = summary.get('unmatched_bank_withdrawal_amount', 0)
    bank_cr_cnt  = int(summary.get('bank_deposit_count',    0))
    bank_dr_cnt  = int(summary.get('bank_withdrawal_count', 0))
    erp_cr_cnt   = int(summary.get('erp_deposit_count',     0))
    erp_dr_cnt   = int(summary.get('erp_withdrawal_count',  0))
    uc_cr_cnt    = int(summary.get('uncat_deposit_count',   0))
    uc_dr_cnt    = int(summary.get('uncat_withdrawal_count',0))
    has_uncat    = bool(uncat_file)

    # Difference = Bank − ERP − Uncat (uncat = ERP fetched but not yet posted)
    # Use pre-computed gap from summary if available, else compute here
    dep_diff = summary.get('deposit_gap',    round(bank_dep - erp_dep - (uncat_dep or 0), 2))
    wdr_diff = summary.get('withdrawal_gap', round(bank_wdr - erp_wdr - (uncat_wdr or 0), 2))

    # Headers — 7 cols: Label | Bank | ERP | Uncat | Difference | Status | Why the difference
    amt_hdrs = ['', '🏦  Bank Statement (₹)', '📊  ERP Ledger (₹)',
                '🗂  ERP Uncategorized (₹) — pending categorization',
                'Difference (₹)  Bank − ERP − Uncat', 'Status', 'Why the difference']
    for ci, h in enumerate(amt_hdrs, 1):
        _hdr_cell(ws, row_c, ci, h, bg=NAVY)
    ws.row_dimensions[row_c].height = 24
    row_c += 1

    dep_lbl = f"Total Deposits (Cr.){f'  [excl. ₹{am_amt:,.0f} ActivMoney]' if am_amt else ''}"
    for label, b_amt, e_amt, u_amt, diff, uc_bank, ub_part, u_cnt in [
        (dep_lbl,
         bank_dep, erp_dep, uncat_dep, dep_diff, uc_dep_bank, ub_dep_amt, uc_cr_cnt),
        ('Total Withdrawals (Dr.)',
         bank_wdr, erp_wdr, uncat_wdr, wdr_diff, uc_wdr_bank, ub_wdr_amt, uc_dr_cnt),
    ]:
        ok   = abs(diff) < 1
        bg   = GREEN_BG if ok else AMBER_BG
        fg_d = GREEN    if ok else RED
        status = '✅ Balanced' if ok else f'⚠ ₹{abs(diff):,.2f} gap'

        # Gap = Bank − ERP − Uncat
        # Uncat = ERP fetched but not yet categorized/posted
        # Remaining gap = entries bank has that ERP hasn't seen at all
        if not ok:
            if diff > 0:
                # Bank > ERP + Uncat — entries in bank not fetched by ERP at all
                parts = []
                if ub_part:
                    parts.append(f'₹{ub_part:,.2f} — in bank, not fetched by ERP at all (post in Zoho)')
                suffix = '  ✅ fully explained' if (abs(round(ub_part - abs(diff), 2)) < 1) else '  ⚠ investigate remaining gap'
                why = ('  |  '.join(parts) + suffix) if parts else f'⚠ ₹{abs(diff):,.2f} — in bank but not in ERP, investigate'
            else:
                # ERP > Bank + Uncat — entries in ERP not in bank (ERP overposted or timing diff)
                why = f'⚠ ₹{abs(diff):,.2f} — ERP has more than bank — verify if entries are duplicated or belong to next period'
        else:
            why = '✅ Bank = ERP Posted + ERP Uncategorized — fully reconciled'

        _data_cell(ws, row_c, 1, label,  bg=GREY_BG, center=False, bold=True)
        _data_cell(ws, row_c, 2, b_amt,  bg=bg, number_fmt='#,##0.00')
        _data_cell(ws, row_c, 3, e_amt,  bg=bg, number_fmt='#,##0.00')
        _data_cell(ws, row_c, 4, u_amt if has_uncat else '—',
                                  bg=bg, number_fmt='#,##0.00')
        _data_cell(ws, row_c, 5, diff,   bg=bg, fg=fg_d, bold=True, number_fmt='#,##0.00')
        _data_cell(ws, row_c, 6, status, bg=bg, fg=fg_d, bold=True)
        _data_cell(ws, row_c, 7, why,    bg='FFFBEB' if not ok else GREEN_BG,
                   fg='92400E' if not ok else GREEN, center=False)
        ws.row_dimensions[row_c].height = 20
        row_c += 1

    # ── Transaction Count by Direction ──────────────────────────────────
    row_c += 1
    ws.merge_cells(f'A{row_c}:G{row_c}')
    c = ws.cell(row_c, 1, 'Transaction Count by Direction')
    c.font = Font(bold=True, size=10, color=WHITE, name='Calibri')
    c.fill = PatternFill('solid', fgColor='374151')
    c.alignment = Alignment(horizontal='left', vertical='center', indent=1)
    ws.row_dimensions[row_c].height = 18
    row_c += 1

    cnt_hdrs = ['', '🏦  Bank Statement', '📊  ERP Ledger',
                '🗂  ERP Uncategorized (pending post)', 'Diff  Bank − ERP − Uncat', '', '']
    for ci, h in enumerate(cnt_hdrs, 1):
        _hdr_cell(ws, row_c, ci, h, bg=NAVY)
    ws.row_dimensions[row_c].height = 24
    row_c += 1

    for dir_lbl, b_cnt, e_cnt, u_cnt, bg, fg in [
        ('Cr  (Deposits — money IN)',
         bank_cr_cnt, erp_cr_cnt, uc_cr_cnt, GREEN_BG, GREEN),
        ('Dr  (Withdrawals — money OUT)',
         bank_dr_cnt, erp_dr_cnt, uc_dr_cnt, RED_BG,   RED),
    ]:
        cnt_diff = b_cnt - e_cnt - (u_cnt if has_uncat else 0)
        _data_cell(ws, row_c, 1, dir_lbl,                           bg=GREY_BG, center=False, bold=True)
        _data_cell(ws, row_c, 2, f'{b_cnt} txns',                   bg=bg, fg=fg, center=True)
        _data_cell(ws, row_c, 3, f'{e_cnt} txns',                   bg=bg, fg=fg, center=True)
        _data_cell(ws, row_c, 4, (f'{u_cnt} txns' if has_uncat else '—'),
                                                                     bg=bg, fg=fg, center=True)
        _data_cell(ws, row_c, 5, cnt_diff,
                   bg=AMBER_BG if cnt_diff else GREEN_BG,
                   fg=RED if cnt_diff else GREEN, bold=True)
        _data_cell(ws, row_c, 6, '', bg=GREY_BG)
        _data_cell(ws, row_c, 7, '', bg=GREY_BG)
        ws.row_dimensions[row_c].height = 20
        row_c += 1

    # ── Unmatched amounts ──
    row_c += 1
    ws.merge_cells(f'A{row_c}:E{row_c}')
    c = ws.cell(row_c, 1, 'Unmatched Transaction Values')
    c.font = Font(bold=True, size=10, color=WHITE, name='Calibri')
    c.fill = PatternFill('solid', fgColor='374151')
    c.alignment = Alignment(horizontal='left', vertical='center', indent=1)
    ws.row_dimensions[row_c].height = 18
    row_c += 1

    unmatched_rows = [
        ('Unmatched in Bank', summary.get('unmatched_bank_amount',0), RED_BG, RED,
         'Post to appropriate account in ERP'),
        ('Unmatched in ERP',  summary.get('unmatched_erp_amount',0),  BLUE_BG, BLUE,
         'Verify if transaction was executed'),
    ]
    for label, amt, bg, fg, action in unmatched_rows:
        _data_cell(ws, row_c, 1, label,  bg=GREY_BG, center=False, bold=True)
        _data_cell(ws, row_c, 2, amt,    bg=bg, fg=fg, bold=True, number_fmt='₹#,##0.00')
        ws.merge_cells(start_row=row_c, start_column=3, end_row=row_c, end_column=6)
        _data_cell(ws, row_c, 3, action, bg=bg, fg=fg, center=False)
        ws.row_dimensions[row_c].height = 18
        row_c += 1

    # ── Duplicate Payment Flags ───────────────────────────────────────────
    duplicates = summary.get('duplicates', [])
    if duplicates:
        row_c += 1
        ws.merge_cells(f'A{row_c}:G{row_c}')
        c = ws.cell(row_c, 1,
                    f'⚠  DUPLICATE PAYMENT ALERTS  —  {len(duplicates)} potential group(s) detected')
        c.font      = Font(bold=True, size=10, color=WHITE, name='Calibri')
        c.fill      = PatternFill('solid', fgColor='7F1D1D')
        c.alignment = Alignment(horizontal='left', vertical='center', indent=1)
        ws.row_dimensions[row_c].height = 18
        row_c += 1

        dup_hdrs = ['#', 'Direction', 'Amount (₹)', 'Count', 'Excess Risk (₹)', 'Dates', 'Descriptions']
        for ci, h in enumerate(dup_hdrs, 1):
            _hdr_cell(ws, row_c, ci, h, bg=NAVY)
        ws.row_dimensions[row_c].height = 18
        row_c += 1

        for di, dup in enumerate(duplicates, 1):
            dates_str = '  /  '.join(d[:10] for d in dup.get('dates', []))
            descs_str = '  //  '.join(str(d)[:40] for d in dup.get('descriptions', []))
            dir_lbl   = '⬇ Dr (Payment)' if dup['direction'] == 'Dr' else '⬆ Cr (Receipt)'
            source    = dup.get('source', 'Bank')
            conf      = dup.get('confidence', 75)
            conf_lbl  = 'Certain' if conf == 100 else 'Probable'
            count     = dup.get('count', '?')
            row_bg    = 'FFF5F5' if di % 2 else RED_BG
            dup_fg    = RED if source == 'Bank' else AMBER
            src_lbl   = f"{dir_lbl}  [{source}  {count}×  {conf_lbl}]"

            _data_cell(ws, row_c, 1, di,                       bg=row_bg, bold=True)
            _data_cell(ws, row_c, 2, src_lbl,                  bg=row_bg, fg=dup_fg)
            _data_cell(ws, row_c, 3, dup['amount'],            bg=row_bg, fg=dup_fg,
                       bold=True, number_fmt='#,##0.00')
            _data_cell(ws, row_c, 4, f"{dup.get('excess_count','?')} extra copy(s)",
                                                                bg=row_bg, fg=dup_fg, bold=True)
            _data_cell(ws, row_c, 5, dup['total_excess'],      bg=row_bg, fg=dup_fg,
                       bold=True, number_fmt='#,##0.00')
            _data_cell(ws, row_c, 6, dates_str,                bg=row_bg, center=False)
            _data_cell(ws, row_c, 7, descs_str,                bg=row_bg, center=False)
            ws.row_dimensions[row_c].height = 18
            row_c += 1

        # Summary row
        total_excess = sum(d['total_excess'] for d in duplicates)
        ws.merge_cells(start_row=row_c, start_column=1, end_row=row_c, end_column=4)
        _data_cell(ws, row_c, 1,
                   f'Total excess amount at risk from potential duplicates:',
                   bg=RED_BG, fg=RED, bold=True, center=False)
        _data_cell(ws, row_c, 5, total_excess, bg=RED_BG, fg=RED,
                   bold=True, number_fmt='#,##0.00')
        ws.merge_cells(start_row=row_c, start_column=6, end_row=row_c, end_column=7)
        _data_cell(ws, row_c, 6,
                   'Investigate before closing books — check if same payment was processed twice',
                   bg=RED_BG, fg=RED, center=False)
        ws.row_dimensions[row_c].height = 20
        row_c += 1

    # Column widths
    col_widths = {'A': 34, 'B': 20, 'C': 20, 'D': 20, 'E': 18, 'F': 18, 'G': 42,
                  'G': 12, 'H': 12, 'I': 12, 'J': 12, 'K': 12, 'L': 12}
    for col, w in col_widths.items():
        ws.column_dimensions[col].width = w


# ── Results Sheets ────────────────────────────────────────────────────────────

def _create_results_sheet(wb, results_df: pd.DataFrame, sheet_name: str,
                           mask, subtitle: str, row_bg: str, hdr_accent: str):
    ws = wb.create_sheet(sheet_name)
    ws.sheet_view.showGridLines = False

    df = results_df[mask].copy()

    # Title row
    ws.merge_cells('A1:N1')
    ws['A1'] = sheet_name
    ws['A1'].font = Font(bold=True, size=12, color=WHITE, name='Calibri')
    ws['A1'].fill = PatternFill('solid', fgColor=NAVY)
    ws['A1'].alignment = Alignment(horizontal='center', vertical='center')
    ws.row_dimensions[1].height = 26

    # Subtitle
    ws.merge_cells('A2:N2')
    ws['A2'] = f"{subtitle}  —  {len(df)} records"
    ws['A2'].font = Font(size=9, color='374151', name='Calibri')
    ws['A2'].alignment = Alignment(horizontal='center', vertical='center')
    ws.row_dimensions[2].height = 14

    if df.empty:
        ws.merge_cells('A4:N4')
        ws['A4'] = 'No records in this category'
        ws['A4'].font = Font(italic=True, color='888888', name='Calibri')
        ws['A4'].alignment = Alignment(horizontal='center')
        return

    # Column definitions
    columns = [
        ('Bank Date',        'Bank_Date',        12, 'date'),
        ('ERP Date',         'ERP_Date',         12, 'date'),
        ('Bank Description', 'Bank_Description', 35, 'text'),
        ('ERP Description',  'ERP_Description',  30, 'text'),
        ('Bank Ref',         'Bank_Ref',         18, 'text'),
        ('ERP Ref',          'ERP_Ref',          14, 'text'),
        ('Dir',              'Direction',         5, 'text'),
        ('Bank Amount (₹)',  'Bank_Amount',       15, 'amount'),
        ('ERP Amount (₹)',   'ERP_Amount',        15, 'amount'),
        ('Diff (₹)',         'Amount_Diff',       12, 'amount'),
        ('Txn Type',         'Transaction_Type',  16, 'text'),
        ('Match Method',     'Match_Method',      22, 'text'),
        ('Conf %',           'Confidence_%',       8, 'number'),
        ('CA Action',        'CA_Action',         35, 'text'),
    ]

    # Section header bands
    ws.merge_cells('A3:B3')
    _hdr_cell(ws, 3, 1, 'BANK STATEMENT', bg=hdr_accent)
    ws.merge_cells('C3:F3')
    _hdr_cell(ws, 3, 3, 'ERP LEDGER', bg=hdr_accent)
    ws.merge_cells('G3:M3')
    _hdr_cell(ws, 3, 7, 'MATCH DETAILS', bg='374151')
    ws.merge_cells('N3:N3')
    _hdr_cell(ws, 3, 14, 'CA ACTION', bg='374151')
    ws.row_dimensions[3].height = 16

    # Column headers
    for ci, (label, _, width, _) in enumerate(columns, 1):
        _hdr_cell(ws, 4, ci, label, bg=NAVY)
    ws.row_dimensions[4].height = 20

    # Data rows
    for ri, (_, row) in enumerate(df.iterrows(), 5):
        bg = row_bg if ri % 2 == 0 else WHITE
        for ci, (_, field, _, fmt) in enumerate(columns, 1):
            val = row.get(field, '')
            if pd.isna(val): val = ''

            if fmt == 'date':
                try:
                    val = pd.to_datetime(val).strftime('%d-%m-%Y') if val != '' else ''
                except: pass
                _data_cell(ws, ri, ci, val, bg=bg)
            elif fmt == 'amount':
                try: val = float(val)
                except: val = 0.0
                diff_fg = RED if field == 'Amount_Diff' and abs(val) > 0.01 else GREEN if field == 'Amount_Diff' else '374151'
                _data_cell(ws, ri, ci, val, bg=bg, fg=diff_fg, number_fmt='#,##0.00')
            elif fmt == 'number':
                try: val = int(val)
                except: val = 0
                conf_fg = GREEN if val >= 75 else AMBER if val >= 45 else RED
                _data_cell(ws, ri, ci, val, bg=bg, fg=conf_fg, bold=True)
            else:
                is_action = field == 'CA_Action'
                _data_cell(ws, ri, ci, str(val), bg=bg, center=not is_action)
        ws.row_dimensions[ri].height = 16

    # Column widths
    for ci, (_, _, width, _) in enumerate(columns, 1):
        ws.column_dimensions[get_column_letter(ci)].width = width

    ws.freeze_panes = 'A5'


# ── Matched Sheet (Matched + Matched Review combined) ─────────────────────────

def _create_matched_sheet(wb, results_df: pd.DataFrame, mask, am_mask=None):
    ws = wb.create_sheet('Matched')
    ws.sheet_view.showGridLines = False

    df = results_df[mask].copy()
    df_high   = df[df['Status'] == 'Matched']
    df_review = df[df['Status'] == 'Matched (Review)']

    # Split review rows: KoinX/uncategorized vs algorithm low-confidence
    uncat_methods = ('Ref Match (Uncategorized)', 'Amount+Date (Uncategorized)')
    df_uncat  = df_review[df_review['Match_Method'].isin(uncat_methods)]
    df_alg_rv = df_review[~df_review['Match_Method'].isin(uncat_methods)]

    ws.merge_cells('A1:N1')
    ws['A1'] = 'Matched Transactions'
    ws['A1'].font      = Font(bold=True, size=12, color=WHITE, name='Calibri')
    ws['A1'].fill      = PatternFill('solid', fgColor=NAVY)
    ws['A1'].alignment = Alignment(horizontal='center', vertical='center')
    ws.row_dimensions[1].height = 26

    df_am  = results_df[am_mask].copy() if am_mask is not None else pd.DataFrame()
    am_total = len(df_am)
    grand_total = len(df) + am_total

    parts = [f"{len(df_high)} fully matched"]
    if len(df_uncat) > 0:
        parts.append(f"{len(df_uncat)} matched via uncategorized data")
    if len(df_alg_rv) > 0:
        parts.append(f"{len(df_alg_rv)} low confidence — verify")
    if am_total > 0:
        parts.append(f"{am_total} ActivMoney (internal)")
    parts.append(f"{grand_total} total bank transactions")

    ws.merge_cells('A2:N2')
    ws['A2'] = '   |   '.join(parts)
    ws['A2'].font      = Font(size=9, color='374151', name='Calibri')
    ws['A2'].alignment = Alignment(horizontal='center', vertical='center')
    ws.row_dimensions[2].height = 14

    columns = [
        ('Bank Date',        'Bank_Date',        12, 'date'),
        ('ERP Date',         'ERP_Date',         12, 'date'),
        ('Bank Description', 'Bank_Description', 35, 'text'),
        ('ERP Description',  'ERP_Description',  30, 'text'),
        ('Bank Ref',         'Bank_Ref',         18, 'text'),
        ('Dir',              'Direction',         5, 'text'),
        ('Amount (₹)',       'Bank_Amount',       15, 'amount'),
        ('ERP Amount (₹)',   'ERP_Amount',        15, 'amount'),
        ('Diff (₹)',         'Amount_Diff',       10, 'amount'),
        ('Txn Type',         'Transaction_Type',  16, 'text'),
        ('Match Method',     'Match_Method',      26, 'text'),
        ('Conf %',           'Confidence_%',       8, 'number'),
        ('Status',           'Status',            14, 'text'),
        ('CA Action',        'CA_Action',         35, 'text'),
    ]

    # Section headers
    ws.merge_cells('A3:F3')
    _hdr_cell(ws, 3, 1, 'BANK STATEMENT', bg=GREEN)
    ws.merge_cells('G3:J3')
    _hdr_cell(ws, 3, 7, 'AMOUNTS', bg='374151')
    ws.merge_cells('K3:N3')
    _hdr_cell(ws, 3, 11, 'MATCH DETAILS', bg='374151')
    ws.row_dimensions[3].height = 15

    for ci, (label, _, width, _) in enumerate(columns, 1):
        _hdr_cell(ws, 4, ci, label, bg=NAVY)
    ws.row_dimensions[4].height = 20

    row = 5
    # Fully matched first
    if not df_high.empty:
        ws.merge_cells(f'A{row}:N{row}')
        ws[f'A{row}'] = f'  ✅  FULLY MATCHED  ({len(df_high)} transactions)'
        ws[f'A{row}'].font      = Font(bold=True, size=9, color=GREEN, name='Calibri')
        ws[f'A{row}'].fill      = PatternFill('solid', fgColor=GREEN_BG)
        ws[f'A{row}'].alignment = Alignment(horizontal='left', vertical='center', indent=1)
        ws.row_dimensions[row].height = 16
        row += 1
        for _, r in df_high.iterrows():
            row = _write_row(ws, row, r, columns, GREEN_BG)

    # Uncategorized-matched section (KoinX / external source)
    if not df_uncat.empty:
        row += 1
        uncat_amt = df_uncat['Bank_Amount'].sum()
        ws.merge_cells(f'A{row}:N{row}')
        ws[f'A{row}'] = (f'  🗂  MATCHED TO ERP UNCATEGORIZED  ({len(df_uncat)} transactions   '
                         f'Total: ₹{uncat_amt:,.2f}   '
                         f'— ERP fetched these from bank but has not categorized/posted them yet. Action: categorize in Zoho Books)')
        ws[f'A{row}'].font      = Font(bold=True, size=9, color='4B5563', name='Calibri')
        ws[f'A{row}'].fill      = PatternFill('solid', fgColor='E0F2FE')
        ws[f'A{row}'].alignment = Alignment(horizontal='left', vertical='center', indent=1)
        ws.row_dimensions[row].height = 18
        row += 1
        for _, r in df_uncat.iterrows():
            row = _write_row(ws, row, r, columns, 'E0F2FE')

    # Algorithm low-confidence review section
    if not df_alg_rv.empty:
        row += 1
        ws.merge_cells(f'A{row}:N{row}')
        ws[f'A{row}'] = (f'  ⚠  VERIFY IF UNCERTAIN  ({len(df_alg_rv)} transactions — '
                         f'amount & date match exactly, low narration similarity only)')
        ws[f'A{row}'].font      = Font(bold=True, size=9, color=AMBER, name='Calibri')
        ws[f'A{row}'].fill      = PatternFill('solid', fgColor=AMBER_BG)
        ws[f'A{row}'].alignment = Alignment(horizontal='left', vertical='center', indent=1)
        ws.row_dimensions[row].height = 16
        row += 1
        for _, r in df_alg_rv.iterrows():
            row = _write_row(ws, row, r, columns, AMBER_BG)

    for ci, (_, _, width, _) in enumerate(columns, 1):
        ws.column_dimensions[get_column_letter(ci)].width = width
    ws.freeze_panes = 'A5'


# ── Action Required Sheet (Unmatched Bank + Unmatched ERP combined) ───────────

def _create_action_sheet(wb, results_df: pd.DataFrame):
    ws = wb.create_sheet('Action Required')
    ws.sheet_view.showGridLines = False

    ub = results_df[results_df['Status'] == 'Unmatched in Bank'].copy()
    ue = results_df[results_df['Status'] == 'Unmatched in ERP'].copy()

    ws.merge_cells('A1:N1')
    ws['A1'] = 'Action Required — Reconciliation Gaps'
    ws['A1'].font      = Font(bold=True, size=12, color=WHITE, name='Calibri')
    ws['A1'].fill      = PatternFill('solid', fgColor='7F1D1D')
    ws['A1'].alignment = Alignment(horizontal='center', vertical='center')
    ws.row_dimensions[1].height = 26

    ws.merge_cells('A2:N2')
    ws['A2'] = (f"{len(ub)} in bank but not in ERP (need to be posted)   |   "
                f"{len(ue)} in ERP but not in bank (verify posting)")
    ws['A2'].font      = Font(size=9, color='374151', name='Calibri')
    ws['A2'].alignment = Alignment(horizontal='center', vertical='center')
    ws.row_dimensions[2].height = 14

    columns = [
        ('Date',             'Bank_Date',         12, 'date'),
        ('ERP Date',         'ERP_Date',          12, 'date'),
        ('Description',      'Bank_Description',  38, 'text'),
        ('ERP Description',  'ERP_Description',   30, 'text'),
        ('Ref No',           'Bank_Ref',          18, 'text'),
        ('Dir',              'Direction',          5, 'text'),
        ('Amount (₹)',       'Bank_Amount',        15, 'amount'),
        ('ERP Amount (₹)',   'ERP_Amount',         15, 'amount'),
        ('Txn Type',         'Transaction_Type',   16, 'text'),
        ('Category',         'Match_Method',       32, 'text'),
        ('CA Action',        'CA_Action',          40, 'text'),
    ]

    for ci, (label, _, width, _) in enumerate(columns, 1):
        _hdr_cell(ws, 3, ci, label, bg=NAVY)
    ws.row_dimensions[3].height = 20

    row = 4

    # Section A: In bank, not in ERP (need to be posted)
    ws.merge_cells(f'A{row}:K{row}')
    ws[f'A{row}'] = (f'  🏦  IN BANK — NOT IN ERP  ({len(ub)} entries)   '
                     f'Total: ₹{ub["Bank_Amount"].sum():,.2f}   '
                     f'→ These need to be posted in Zoho Books')
    ws[f'A{row}'].font      = Font(bold=True, size=9, color='7F1D1D', name='Calibri')
    ws[f'A{row}'].fill      = PatternFill('solid', fgColor=RED_BG)
    ws[f'A{row}'].alignment = Alignment(horizontal='left', vertical='center', indent=1)
    ws.row_dimensions[row].height = 18
    row += 1

    for _, r in ub.iterrows():
        row = _write_row(ws, row, r, columns, RED_BG, alt_bg='FFF5F5')

    # Section B: In ERP, not in bank
    row += 1
    ws.merge_cells(f'A{row}:K{row}')
    ws[f'A{row}'] = (f'  📊  IN ERP — NOT IN BANK  ({len(ue)} entries)   '
                     f'Total: ₹{ue["ERP_Amount"].sum():,.2f}   '
                     f'→ Verify if payment was actually made / receipt actually received')
    ws[f'A{row}'].font      = Font(bold=True, size=9, color=BLUE, name='Calibri')
    ws[f'A{row}'].fill      = PatternFill('solid', fgColor=BLUE_BG)
    ws[f'A{row}'].alignment = Alignment(horizontal='left', vertical='center', indent=1)
    ws.row_dimensions[row].height = 18
    row += 1

    for _, r in ue.iterrows():
        row = _write_row(ws, row, r, columns, BLUE_BG, alt_bg='F0F7FF')

    for ci, (_, _, width, _) in enumerate(columns, 1):
        ws.column_dimensions[get_column_letter(ci)].width = width
    ws.freeze_panes = 'A4'


# ── Shared row writer ──────────────────────────────────────────────────────────

def _write_row(ws, row: int, r, columns, base_bg: str, alt_bg: str = None) -> int:
    bg = alt_bg if (alt_bg and row % 2 == 0) else base_bg
    for ci, (_, field, _, fmt) in enumerate(columns, 1):
        val = r.get(field, '')
        if pd.isna(val): val = ''
        if fmt == 'date':
            try: val = pd.to_datetime(val).strftime('%d-%m-%Y') if val != '' else ''
            except: pass
            _data_cell(ws, row, ci, val, bg=bg)
        elif fmt == 'amount':
            try: val = float(val)
            except: val = 0.0
            diff_fg = RED if field == 'Amount_Diff' and abs(val) > 0.01 else \
                      GREEN if field == 'Amount_Diff' else '374151'
            _data_cell(ws, row, ci, val, bg=bg, fg=diff_fg, number_fmt='#,##0.00')
        elif fmt == 'number':
            try: val = int(val)
            except: val = 0
            conf_fg = GREEN if val >= 75 else AMBER if val >= 45 else RED
            _data_cell(ws, row, ci, val, bg=bg, fg=conf_fg, bold=True)
        else:
            _data_cell(ws, row, ci, str(val), bg=bg,
                       center=(field not in ('CA_Action','Bank_Description','ERP_Description','Match_Method')))
    ws.row_dimensions[row].height = 16
    return row + 1


# ── AI Classification Sheet ───────────────────────────────────────────────────

def _create_ai_sheet(wb, results_df: pd.DataFrame, ai_classifications: list):
    """
    Sheet 5 — AI Suggestions.
    Maps AI-classified categories back to the unmatched bank transactions
    and displays them in a clean, actionable table.
    """
    ws = wb.create_sheet('AI Suggestions')
    ws.sheet_view.showGridLines = False

    PURPLE    = '5B21B6'
    PURPLE_BG = 'EDE9FE'

    ws.merge_cells('A1:L1')
    ws['A1'] = '🤖  AI Transaction Classification  —  Suggested Account Heads for Unmatched Entries'
    ws['A1'].font      = Font(bold=True, size=12, color=WHITE, name='Calibri')
    ws['A1'].fill      = PatternFill('solid', fgColor=PURPLE)
    ws['A1'].alignment = Alignment(horizontal='center', vertical='center')
    ws.row_dimensions[1].height = 28

    ws.merge_cells('A2:L2')
    ws['A2'] = (f'{len(ai_classifications)} transactions classified by AI  —  '
                f'Verify each suggestion before posting in Zoho Books.  '
                f'High confidence = strong match.  Medium/Low = review carefully.')
    ws['A2'].font      = Font(size=9, color='374151', name='Calibri')
    ws['A2'].alignment = Alignment(horizontal='center', vertical='center')
    ws.row_dimensions[2].height = 16

    columns = [
        ('#',              'id',           4,  'number'),
        ('Date',           'date',        12,  'date'),
        ('Dir',            'direction',    5,  'text'),
        ('Amount (₹)',     'amount',      15,  'amount'),
        ('Bank Description', 'description', 42, 'text'),
        ('AI Category',    'category',    22,  'text'),
        ('Suggested Account Head', 'account_head', 30, 'text'),
        ('Confidence',     'confidence',  12,  'text'),
        ('AI Note',        'note',        38,  'text'),
        ('CA Override',    '',            28,  'blank'),
    ]

    for ci, (label, _, width, _) in enumerate(columns, 1):
        _hdr_cell(ws, 3, ci, label, bg=PURPLE)
    ws.row_dimensions[3].height = 22

    # Build a lookup: id → AI result
    ai_map = {str(item.get('id', '')): item for item in ai_classifications}

    # Get unmatched bank rows from results_df
    ub_df = results_df[results_df['Status'] == 'Unmatched in Bank'].copy().reset_index()

    row = 4
    for idx, r in ub_df.iterrows():
        ai = ai_map.get(str(idx)) or {}
        category   = ai.get('category',    'Unknown')
        acct_head  = ai.get('account_head','—')
        confidence = ai.get('confidence',  '—')
        note       = ai.get('note',        '')

        conf_bg = GREEN_BG if confidence == 'High' else AMBER_BG if confidence == 'Medium' else RED_BG
        conf_fg = GREEN    if confidence == 'High' else AMBER     if confidence == 'Medium' else RED
        row_bg  = PURPLE_BG if row % 2 == 0 else WHITE

        amt  = float(r.get('Bank_Amount', 0) or 0)
        date_str = ''
        try:
            date_str = pd.to_datetime(r.get('Bank_Date', '')).strftime('%d-%m-%Y')
        except Exception:
            pass

        vals = [
            (idx + 1,      '374151', WHITE,    None,          False),
            (date_str,     '374151', row_bg,   None,          True),
            (r.get('Direction',''), '374151', row_bg, None,   True),
            (amt,          '374151', row_bg,   '#,##0.00',    True),
            (str(r.get('Bank_Description',''))[:80], '374151', row_bg, None, False),
            (category,     PURPLE,   PURPLE_BG, None,         True),
            (acct_head,    '1E3A5F', 'EFF6FF',  None,         False),
            (confidence,   conf_fg,  conf_bg,   None,         True),
            (note,         '374151', row_bg,    None,         False),
            ('',           '374151', 'FAFAFA',  None,         False),   # CA override — blank
        ]

        for ci, (val, fg, bg, fmt, center) in enumerate(vals, 1):
            c = ws.cell(row, ci, val)
            c.font      = Font(size=9, color=fg, name='Calibri',
                               bold=(ci in (6, 7)))
            c.fill      = PatternFill('solid', fgColor=bg)
            c.alignment = Alignment(horizontal='center' if center else 'left',
                                    vertical='center', wrap_text=False)
            c.border    = _thin()
            if fmt:
                c.number_format = fmt
        ws.row_dimensions[row].height = 16
        row += 1

    # Note row at the bottom
    row += 1
    ws.merge_cells(f'A{row}:L{row}')
    note_c = ws.cell(row, 1,
        '💡  How to use:  Copy the "Suggested Account Head" value → open Zoho Books → find the transaction → categorize it under that account head.  '
        'The "CA Override" column is for your notes if you choose a different account head.')
    note_c.font      = Font(size=8, color='475569', italic=True, name='Calibri')
    note_c.fill      = PatternFill('solid', fgColor='F8FAFC')
    note_c.alignment = Alignment(horizontal='left', vertical='center', indent=1, wrap_text=True)
    ws.row_dimensions[row].height = 28

    col_widths = [4, 12, 5, 15, 42, 22, 30, 12, 38, 28]
    for ci, w in enumerate(col_widths, 1):
        ws.column_dimensions[get_column_letter(ci)].width = w

    ws.freeze_panes = 'A4'

# ── Missing Transactions Sheet ────────────────────────────────────────────────

def _create_missing_transactions_sheet(wb, missing: dict, summary: dict):
    from openpyxl.styles import Font, PatternFill, Alignment, Border, Side

    NAVY     = '1E3A5F'
    RED_HDR  = 'C0392B'
    AMBER_HDR= 'D97706'
    GREY_HDR = '374151'
    RED_BG   = 'FEF2F2'
    AMBER_BG = 'FFFBEB'
    PROOF_BG = 'EFF6FF'
    ALT_BG   = 'F9FAFB'
    WHITE    = 'FFFFFF'

    THIN = Border(
        left=Side(style='thin', color='D1D5DB'),
        right=Side(style='thin', color='D1D5DB'),
        top=Side(style='thin', color='D1D5DB'),
        bottom=Side(style='thin', color='D1D5DB'),
    )

    ws  = wb.create_sheet('Missing Transactions')
    ws.sheet_view.showGridLines = False
    row = 1

    def _hdr(r, c, val, bg=NAVY, fg=WHITE, bold=True, size=11, span=None, height=22):
        cell = ws.cell(r, c, val)
        cell.font      = Font(bold=bold, size=size, color=fg, name='Calibri')
        cell.fill      = PatternFill('solid', fgColor=bg)
        cell.alignment = Alignment(horizontal='left', vertical='center', indent=1, wrap_text=True)
        cell.border    = THIN
        ws.row_dimensions[r].height = height
        if span:
            ws.merge_cells(start_row=r, start_column=c, end_row=r, end_column=c+span-1)
        return cell

    def _cell(r, c, val, bg=WHITE, fg='1F2937', bold=False, num_fmt=None, center=False, span_end=None):
        cell = ws.cell(r, c, val)
        cell.font      = Font(bold=bold, size=10, color=fg, name='Calibri')
        cell.fill      = PatternFill('solid', fgColor=bg)
        cell.alignment = Alignment(
            horizontal='center' if center else 'left',
            vertical='center', indent=0 if center else 1, wrap_text=True
        )
        cell.border    = THIN
        if num_fmt:
            cell.number_format = num_fmt
        ws.row_dimensions[r].height = 18
        if span_end:
            ws.merge_cells(start_row=r, start_column=c, end_row=r, end_column=span_end)
        return cell

    # Title banner
    ws.merge_cells(f'A{row}:H{row}')
    title_txt = 'Missing Transaction Analysis - In Bank not in Books & vice-versa'
    c = ws.cell(row, 1, title_txt)
    c.font      = Font(bold=True, size=13, color=WHITE, name='Calibri')
    c.fill      = PatternFill('solid', fgColor=NAVY)
    c.alignment = Alignment(horizontal='center', vertical='center')
    ws.row_dimensions[row].height = 28
    row += 1

    net_proof  = missing.get('net_proof', {})
    diff       = net_proof.get('closing_balance_diff', 0)
    period     = summary.get('period', '')
    explained  = net_proof.get('is_fully_explained', False)
    status_str = 'FULLY EXPLAINED' if explained else 'PARTIALLY EXPLAINED - investigate further'
    diff_color = '166534' if explained else 'C0392B'
    ws.merge_cells(f'A{row}:H{row}')
    sub = ws.cell(row, 1, f'Period: {period}  |  Closing Balance Diff: Rs.{diff:,.2f}  |  Status: {status_str}')
    sub.font      = Font(bold=True, size=11, color=WHITE, name='Calibri')
    sub.fill      = PatternFill('solid', fgColor=diff_color)
    sub.alignment = Alignment(horizontal='center', vertical='center')
    ws.row_dimensions[row].height = 20
    row += 2

    # ── SECTION 1: In Bank NOT in Books ──────────────────────────────────────
    bank_items = missing.get('bank_not_in_books', [])
    ws.merge_cells(f'A{row}:H{row}')
    s1_lbl = f'SECTION 1: In Bank Statement but NOT Recorded in Books  ({len(bank_items)} item(s))'
    _hdr(row, 1, s1_lbl, bg=RED_HDR, size=11, height=22)
    row += 1

    if bank_items:
        col_hdrs = ['#', 'Date', 'Bank Description', 'Ref No.', 'Amount (Rs.)', 'Dr/Cr', 'Category', 'Required Action']
        for ci, h in enumerate(col_hdrs, 1):
            _hdr(row, ci, h, bg='991B1B', size=10, height=18)
        row += 1
        for i, item in enumerate(bank_items, 1):
            bg  = RED_BG if i % 2 else 'FFF5F5'
            pri = item.get('priority', 'MEDIUM')
            fg  = '991B1B' if pri == 'HIGH' else ('92400E' if pri == 'MEDIUM' else '1F2937')
            _cell(row, 1, i,                                    bg=bg, bold=True, center=True)
            _cell(row, 2, item.get('date', ''),                 bg=bg)
            _cell(row, 3, str(item.get('description', ''))[:80],bg=bg, fg=fg, bold=(pri == 'HIGH'))
            _cell(row, 4, item.get('ref_no', ''),               bg=bg)
            _cell(row, 5, item.get('amount', 0),                bg=bg, bold=True, num_fmt='#,##0.00', fg=fg)
            _cell(row, 6, item.get('direction', ''),            bg=bg, center=True)
            _cell(row, 7, item.get('category', ''),             bg=bg)
            _cell(row, 8, item.get('action', ''),               bg=bg)
            row += 1
        dr_tot = sum(x['amount'] for x in bank_items if x['direction'] == 'Dr')
        cr_tot = sum(x['amount'] for x in bank_items if x['direction'] == 'Cr')
        sub_lbl = f'Sub-total: Debits Rs.{dr_tot:,.2f}  |  Credits Rs.{cr_tot:,.2f}  |  Net impact: Rs.{dr_tot-cr_tot:,.2f}'
        _cell(row, 1, sub_lbl, bg='FEE2E2', bold=True, fg='991B1B', span_end=4)
        _cell(row, 5, dr_tot - cr_tot, bg='FEE2E2', bold=True, num_fmt='#,##0.00', fg='991B1B')
        _cell(row, 6, 'Net Dr-Cr impact on closing balance diff', bg='FEE2E2', fg='991B1B', span_end=8)
        row += 2
    else:
        ws.merge_cells(f'A{row}:H{row}')
        _cell(row, 1, 'No unrecorded bank transactions - all bank entries are in Books', bg='DCFCE7', bold=True, fg='166534')
        row += 2

    # ── SECTION 2: In Books NOT in Bank ──────────────────────────────────────
    books_items = missing.get('books_not_in_bank', [])
    ws.merge_cells(f'A{row}:H{row}')
    s2_lbl = f'SECTION 2: In Books (ERP) but NOT found in Bank Statement  ({len(books_items)} item(s))'
    _hdr(row, 1, s2_lbl, bg=AMBER_HDR, size=11, height=22)
    row += 1

    if books_items:
        col_hdrs = ['#', 'Date', 'ERP Description', 'Ref No.', 'Amount (Rs.)', 'Dr/Cr', 'Category', 'Required Action']
        for ci, h in enumerate(col_hdrs, 1):
            _hdr(row, ci, h, bg='92400E', size=10, height=18)
        row += 1
        for i, item in enumerate(books_items, 1):
            bg  = AMBER_BG if i % 2 else 'FEFCE8'
            pri = item.get('priority', 'MEDIUM')
            fg  = '92400E' if pri == 'HIGH' else ('78350F' if pri == 'MEDIUM' else '1F2937')
            _cell(row, 1, i,                                     bg=bg, bold=True, center=True)
            _cell(row, 2, item.get('date', ''),                  bg=bg)
            _cell(row, 3, str(item.get('description', ''))[:80], bg=bg, fg=fg, bold=(pri == 'HIGH'))
            _cell(row, 4, item.get('ref_no', ''),                bg=bg)
            _cell(row, 5, item.get('amount', 0),                 bg=bg, bold=True, num_fmt='#,##0.00', fg=fg)
            _cell(row, 6, item.get('direction', ''),             bg=bg, center=True)
            _cell(row, 7, item.get('category', ''),              bg=bg)
            _cell(row, 8, item.get('action', ''),                bg=bg)
            row += 1
        dr_tot = sum(x['amount'] for x in books_items if x['direction'] == 'Dr')
        cr_tot = sum(x['amount'] for x in books_items if x['direction'] == 'Cr')
        sub_lbl = f'Sub-total: Debits Rs.{dr_tot:,.2f}  |  Credits Rs.{cr_tot:,.2f}  |  Net impact: Rs.{dr_tot-cr_tot:,.2f}'
        _cell(row, 1, sub_lbl, bg='FEF3C7', bold=True, fg='92400E', span_end=4)
        _cell(row, 5, dr_tot - cr_tot, bg='FEF3C7', bold=True, num_fmt='#,##0.00', fg='92400E')
        _cell(row, 6, 'Net Dr-Cr impact on closing balance diff', bg='FEF3C7', fg='92400E', span_end=8)
        row += 2
    else:
        ws.merge_cells(f'A{row}:H{row}')
        _cell(row, 1, 'No phantom ERP entries - all Books entries found in Bank Statement', bg='DCFCE7', bold=True, fg='166534')
        row += 2

    # ── SECTION 3: Duplicates ─────────────────────────────────────────────────
    all_dupes = missing.get('bank_duplicates', []) + missing.get('books_duplicates', [])
    if all_dupes:
        ws.merge_cells(f'A{row}:H{row}')
        _hdr(row, 1, f'SECTION 3: Duplicate Entries Detected  ({len(all_dupes)} group(s))',
             bg=GREY_HDR, size=11, height=22)
        row += 1
        dup_hdrs = ['#', 'Source', 'Dr/Cr', 'Amount (Rs.)', 'Occurrences', 'Excess Risk (Rs.)', 'Dates', 'Description']
        for ci, h in enumerate(dup_hdrs, 1):
            _hdr(row, ci, h, bg='374151', size=10, height=18)
        row += 1
        for i, dup in enumerate(all_dupes, 1):
            bg     = ALT_BG if i % 2 else WHITE
            src    = dup.get('source', '?')
            fg_dup = 'C0392B' if src == 'Bank' else '92400E'
            _cell(row, 1, i,                                           bg=bg, bold=True, center=True)
            _cell(row, 2, src,                                         bg=bg, fg=fg_dup, bold=True)
            _cell(row, 3, dup.get('direction', ''),                    bg=bg, center=True)
            _cell(row, 4, dup.get('amount', 0),                        bg=bg, bold=True, num_fmt='#,##0.00')
            _cell(row, 5, f"{dup.get('count','?')}x ({dup.get('excess_count','?')} extra)", bg=bg, fg=fg_dup)
            _cell(row, 6, dup.get('total_excess', 0),                  bg=bg, bold=True, num_fmt='#,##0.00', fg=fg_dup)
            _cell(row, 7, ' / '.join(str(d)[:10] for d in dup.get('dates', [])), bg=bg)
            _cell(row, 8, str(dup.get('descriptions', ['?'])[0])[:60], bg=bg)
            row += 1
        row += 1

    # ── SECTION 4: Arithmetic Proof ──────────────────────────────────────────
    ws.merge_cells(f'A{row}:H{row}')
    _hdr(row, 1, 'SECTION 4: Net Arithmetic Verification - Closing Balance Difference Explained',
         bg='1D4ED8', size=11, height=22)
    row += 1

    proof_rows = [
        ('Closing Balance Difference (Bank CB - Books CB)',
         diff, '= Difference to explain'),
        ('(A) Bank Debits not in Books  (bank payments not posted in ERP)',
         net_proof.get('bank_debits_not_booked', 0), 'Add: unrecorded expense entries'),
        ('(B) Bank Credits not in Books  (bank receipts not posted in ERP)',
         -net_proof.get('bank_credits_not_booked', 0), 'Less: unrecorded income entries'),
        ('(C) Books Debits not in Bank  (ERP payments not executed or duplicate)',
         -net_proof.get('books_debits_not_in_bank', 0), 'Less: phantom payment entries'),
        ('(D) Books Credits not in Bank  (ERP receipts not received)',
         net_proof.get('books_credits_not_in_bank', 0), 'Add: phantom receipt entries'),
    ]
    if net_proof.get('duplicate_erp_excess', 0) != 0:
        proof_rows.append((
            '(E) ERP Duplicate Excess  (over-recorded entries)',
            net_proof.get('duplicate_erp_excess', 0), 'Adjust for duplicates'
        ))

    for label, amt, note in proof_rows:
        bg   = PROOF_BG if label.startswith('Closing') else WHITE
        bold = label.startswith('Closing')
        _cell(row, 1, label, bg=bg, bold=bold, span_end=4)
        _cell(row, 5, amt,   bg=bg, bold=bold, num_fmt='Rs.#,##0.00')
        _cell(row, 6, note,  bg=bg, span_end=8)
        row += 1

    explained_amt = net_proof.get('total_explained', 0)
    unexplained   = net_proof.get('unexplained_gap', 0)
    bg_exp        = 'DCFCE7' if abs(unexplained) < 1.0 else 'FEF2F2'
    fg_exp        = '166534' if abs(unexplained) < 1.0 else 'C0392B'
    _cell(row, 1, '= Total Amount Explained by Above Items', bg=bg_exp, bold=True, fg=fg_exp, span_end=4)
    _cell(row, 5, explained_amt, bg=bg_exp, bold=True, num_fmt='Rs.#,##0.00', fg=fg_exp)
    match_lbl = ('MATCHES! Difference fully explained.' if abs(unexplained) < 1.0
                 else f'GAP of Rs.{unexplained:,.2f} - investigate further')
    _cell(row, 6, match_lbl, bg=bg_exp, bold=True, fg=fg_exp, span_end=8)
    ws.row_dimensions[row].height = 22
    row += 1

    if abs(unexplained) >= 1.0:
        ws.merge_cells(f'A{row}:H{row}')
        gap_txt = (f'Unexplained gap: Rs.{unexplained:,.2f} - Check timing differences, '
                   'bank charges, rounding, or entries outside the reconciliation period')
        _cell(row, 1, gap_txt, bg='FEF2F2', bold=True, fg='C0392B')
        ws.row_dimensions[row].height = 20

    # Column widths
    for col, w in [('A', 6), ('B', 12), ('C', 45), ('D', 18), ('E', 16),
                   ('F', 10), ('G', 30), ('H', 50)]:
        ws.column_dimensions[col].width = w

