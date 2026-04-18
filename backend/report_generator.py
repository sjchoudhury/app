"""
Excel Report Generator Module.
Creates multi-sheet Excel reports with conditional formatting.
CA-grade output: column grouping, action dropdowns, filing readiness, freeze panes.
"""
import pandas as pd
from openpyxl import Workbook
from openpyxl.styles import Font, PatternFill, Alignment, Border, Side
from openpyxl.chart import PieChart, Reference
from openpyxl.chart.series import DataPoint
from openpyxl.utils.dataframe import dataframe_to_rows
from openpyxl.utils import get_column_letter
from openpyxl.worksheet.datavalidation import DataValidation
from typing import Dict
import io
import logging
from datetime import datetime

logger = logging.getLogger(__name__)


# ── GST Executive Summary Sheet ────────────────────────────────────────────────

def _create_gst_exec_summary(wb, summary: Dict):
    """
    Sheet 1 — GST Reconciliation Executive Summary.
    One-page KPI overview for CFO / statutory auditor.
    """
    ws = wb.create_sheet(title='Executive Summary')
    ws.sheet_view.showGridLines = False

    NAVY   = '1F4E79'; WHITE  = 'FFFFFF'; GREEN  = '166534'; GREEN_BG = 'DCFCE7'
    AMBER  = 'B45309'; AMBER_BG = 'FEF9C3'; RED = 'B91C1C'; RED_BG = 'FEE2E2'
    BLUE   = '1D4ED8'; BLUE_BG  = 'DBEAFE'; GREY_BG = 'F8FAFC'; ALT_BG = 'F1F5F9'

    def _s(style='thin', color='D1D5DB'):
        return Side(style=style, color=color)
    def _thin():
        s = _s()
        return Border(left=s, right=s, top=s, bottom=s)

    def _c(row, col, value='', bg=None, fg=WHITE, bold=False, size=10,
           halign='left', wrap=False):
        c = ws.cell(row=row, column=col, value=value)
        c.font      = Font(name='Calibri', size=size, bold=bold, color=fg)
        c.alignment = Alignment(horizontal=halign, vertical='center', wrap_text=wrap)
        if bg: c.fill = PatternFill('solid', fgColor=bg)
        c.border    = _thin()
        return c

    def _m(r1, c1, r2, c2, value='', bg=None, fg=WHITE, bold=False, size=10,
           halign='left', wrap=False):
        ws.merge_cells(start_row=r1, start_column=c1, end_row=r2, end_column=c2)
        return _c(r1, c1, value, bg, fg, bold, size, halign, wrap)

    for col, w in [(1,3),(2,28),(3,22),(4,22),(5,22),(6,3)]:
        ws.column_dimensions[get_column_letter(col)].width = w
    ws.row_dimensions[1].height = 6

    # Header
    for r in [2,3,4]:
        ws.row_dimensions[r].height = {2:12, 3:32, 4:10}[r]
    _m(2, 2, 2, 5, bg=NAVY)
    _m(3, 2, 3, 5, 'GST Reconciliation — Executive Summary', NAVY, WHITE, True, 18, 'left')
    _m(4, 2, 4, 5, bg=NAVY)

    gstin     = summary.get('gstin', '') or '—'
    period    = summary.get('return_period') or summary.get('period','—')
    company   = summary.get('company','—')
    run_date  = datetime.now().strftime('%d %b %Y, %H:%M')

    ws.row_dimensions[6].height = 16
    _m(6, 2, 6, 3, f'GSTIN: {gstin}  |  Company: {company}', BLUE_BG, NAVY, False, 10, 'left')
    _m(6, 4, 6, 5, f'Return Period: {period}  |  Run: {run_date}', BLUE_BG, NAVY, False, 10, 'left')
    ws.row_dimensions[7].height = 6

    # KPI row
    sc = summary.get('status_counts', {})
    sv = summary.get('status_values', {})
    # Compute match_rate from status_counts if not in summary (fallback)
    _mr_raw = summary.get('match_rate', None)
    if _mr_raw is None or float(_mr_raw or 0) == 0:
        _gst_total = (sc.get('Fully Reconciled',0) + sc.get('GST Amount Mismatch',0) +
                      sc.get('Tax Type Mismatch',0) + sc.get('Missing in IMS',0) +
                      sc.get('Date Difference',0))
        _mr_raw = round(sc.get('Fully Reconciled',0) / _gst_total * 100, 1) if _gst_total > 0 else 0
    match_rate    = float(_mr_raw or 0)
    total_inv     = summary.get('books_records', 0)
    fully_rec     = sc.get('Fully Reconciled', 0)
    missing_ims   = sc.get('Missing in IMS', 0)
    missing_books = sc.get('Missing in Books', 0)
    itc_at_risk   = round(float((sv.get('Missing in IMS') or {}).get('gst', 0)), 2)

    # Use match_rate directly from summary (already computed in reconciliation_logic)
    mr_val  = float(match_rate or 0)
    rate_c  = GREEN if mr_val >= 95 else (AMBER if mr_val >= 80 else RED)
    rate_bg = GREEN_BG if mr_val >= 95 else (AMBER_BG if mr_val >= 80 else RED_BG)
    kpis = [
        ('Match Rate',       f'{mr_val:.1f}%',    rate_c,  rate_bg),
        ('Fully Reconciled', str(fully_rec),       GREEN,   GREEN_BG),
        ('Missing in IMS',   str(missing_ims),     RED if missing_ims > 0 else GREEN,  RED_BG if missing_ims > 0 else GREEN_BG),
        ('ITC at Risk',      f'₹{itc_at_risk:,.2f}', RED if itc_at_risk > 0 else GREEN, RED_BG if itc_at_risk > 0 else GREEN_BG),
    ]
    kpi_row = 8
    for r_off in [0,1,2,3]:
        ws.row_dimensions[kpi_row+r_off].height = {0:13,1:28,2:13,3:6}[r_off]
    for i, (label, val, fg_c, bg_c) in enumerate(kpis):
        col = 2 + i
        _c(kpi_row,   col, label, bg_c, '374151', False, 9,  'center')
        _c(kpi_row+1, col, val,   bg_c, fg_c,     True,  18, 'center')
        _c(kpi_row+2, col, '',    bg_c, fg_c, False, 9, 'center')

    # Secondary stats
    sr = kpi_row + 4
    ws.row_dimensions[sr].height   = 13
    ws.row_dimensions[sr+1].height = 18
    ws.row_dimensions[sr+2].height = 6
    sec_kpis = [
        ('Total Invoices',    str(total_inv)),
        ('Missing in Books',  str(missing_books)),
        ('GST Mismatches',    str(sc.get('GST Amount Mismatch',0) + sc.get('Tax Type Mismatch',0))),
        ('Non-GST Vendors',   str(sc.get('Non-GST Vendor',0))),
    ]
    for i, (label, val) in enumerate(sec_kpis):
        col = 2 + i
        _c(sr,   col, label, GREY_BG, '374151', False, 9,  'center')
        _c(sr+1, col, val,   WHITE,   NAVY,     True,  11, 'center')

    # Risk flags
    rr = sr + 3
    ws.row_dimensions[rr].height = 14
    _m(rr, 2, rr, 5, '  RISK FLAGS', NAVY, WHITE, True, 10)
    risks = []
    if itc_at_risk > 0:
        risks.append((f'🔴  ITC at Risk: ₹{itc_at_risk:,.2f} — {missing_ims} invoice(s) missing in IMS portal', RED, RED_BG))
    if missing_books > 0:
        risks.append((f'🟡  {missing_books} invoice(s) present in IMS but missing in Books — verify receipt', AMBER, AMBER_BG))
    gst_mm = sc.get('GST Amount Mismatch',0)
    if gst_mm > 0:
        risks.append((f'🟡  {gst_mm} invoice(s) with GST amount mismatch — check CGST/SGST/IGST values', AMBER, AMBER_BG))
    if not risks:
        risks.append(('✅  No significant risks — reconciliation is clean', GREEN, GREEN_BG))
    for j, (msg, fg_c, bg_c) in enumerate(risks):
        r = rr + 1 + j
        ws.row_dimensions[r].height = 18
        _m(r, 2, r, 5, f'  {msg}', bg_c, fg_c, False, 9, 'left', wrap=True)

    # Footer
    last = ws.max_row + 2
    ws.row_dimensions[last].height = 12
    _m(last, 2, last, 5,
       f'  Report generated on {run_date} by FinRecon',
       ALT_BG, '94A3B8', False, 8)




# Color definitions (RGB hex without #)
COLORS = {
    'green': '90EE90',
    'red': 'FFCCCB',
    'orange': 'FFE4B5',
    'blue': 'ADD8E6',
    'yellow': 'FFFFE0',
    'header': '1F4E79',        # Dark navy blue header
    'header_font': 'FFFFFF',
    'books_col': 'DBEAFE',     # Light blue for Books columns
    'portal_col': 'F3F4F6',   # Light grey for Portal columns
    'diff_col': 'FEF9C3',     # Light yellow for diff columns
    'action_col': 'F0FDF4',   # Light mint for action columns
    'subheader_books': '1D4ED8',    # Blue for Books subheader
    'subheader_portal': '374151',   # Dark grey for Portal subheader
    'subheader_diff': 'B45309',     # Amber for Diff subheader
    'subheader_action': '166534',   # Dark green for Action subheader
}

STATUS_COLORS = {
    'Fully Reconciled': COLORS['green'],
    'GST Amount Mismatch': COLORS['red'],
    'Tax Type Mismatch': COLORS['red'],
    'Missing in IMS': COLORS['orange'],
    'Missing in Books': COLORS['blue'],
    'Date Difference': COLORS['yellow'],
    'Non-GST Vendor': 'D3D3D3',
    'Carry Forward — Now Filed':     'C8F7C5',  # soft green — resolved
    'Carry Forward — Still Pending': 'FFD6A5',  # amber-orange — escalate
    'Cancelled — Credit Note Issued': 'F3E8FF',  # soft purple — void
}

# Column group definitions: (column_key, display_name, group)
# group: 'books', 'portal', 'diff', 'action'
COLUMN_GROUPS = {
    'Invoice_No':         ('Invoice No',              'key'),
    'Vendor_Name':        ('Vendor Name',             'key'),
    'Books_Date':         ('Invoice Date (Books)',    'books'),
    'Books_Amount':       ('Taxable Value (Books)',   'books'),
    'Books_CGST':         ('CGST (Books)',            'books'),
    'Books_SGST':         ('SGST (Books)',            'books'),
    'Books_IGST':         ('IGST (Books)',            'books'),
    'IMS_Taxable_Value':  ('Taxable Value (Portal)',  'portal'),
    'IMS_Date':           ('Invoice Date (Portal)',   'portal'),
    'IMS_CGST':           ('CGST (Portal)',           'portal'),
    'IMS_SGST':           ('SGST (Portal)',           'portal'),
    'IMS_IGST':           ('IGST (Portal)',           'portal'),
    'Amount_Diff':        ('Taxable Value Diff',      'diff'),
    'CGST_Diff':          ('CGST Diff',               'diff'),
    'SGST_Diff':          ('SGST Diff',               'diff'),
    'IGST_Diff':          ('IGST Diff',               'diff'),
    'IMS_Action_Status':  ('Portal Action Status',    'portal'),
    'GST_Rate':           ('GST Rate',                'books'),
    'Reason':             ('Reason',                  'action'),
    'Action_Required':    ('Action Required',         'action'),
    'CA_Action':          ('CA Action',               'action'),
}

GROUP_FILL_COLORS = {
    'key':    None,
    'books':  COLORS['books_col'],
    'portal': COLORS['portal_col'],
    'diff':   COLORS['diff_col'],
    'action': COLORS['action_col'],
}

GROUP_HEADER_COLORS = {
    'key':    COLORS['header'],
    'books':  'COLORS_books',
    'portal': 'COLORS_portal',
    'diff':   'COLORS_diff',
    'action': 'COLORS_action',
}

SHEET_COLUMNS = {
    # CA_Action moved to col 3 so CA sees it immediately without scrolling
    'Matched': [
        'Invoice_No', 'Vendor_Name', 'CA_Action',
        'Books_Date', 'Books_Amount', 'Books_CGST', 'Books_SGST', 'Books_IGST',
        'IMS_Taxable_Value', 'IMS_Date', 'IMS_CGST', 'IMS_SGST', 'IMS_IGST',
        'IMS_Action_Status',
    ],
    'Issues & Mismatches': [
        'Invoice_No', 'Vendor_Name', 'CA_Action',
        'Books_Date', 'Books_Amount', 'GST_Rate',
        'Books_CGST', 'Books_SGST', 'Books_IGST',
        'IMS_Taxable_Value', 'IMS_CGST', 'IMS_SGST', 'IMS_IGST',
        'Amount_Diff', 'CGST_Diff', 'SGST_Diff', 'IGST_Diff',
        'IMS_Action_Status', 'Reason', 'Action_Required',
    ],
    'Missing in IMS': [
        'Invoice_No', 'Vendor_Name', 'CA_Action',
        'Books_Date', 'Books_Amount', 'GST_Rate',
        'Books_CGST', 'Books_SGST', 'Books_IGST',
        'Action_Required',
    ],
    'Missing in Books': [
        'Invoice_No', 'Vendor_Name', 'CA_Action',
        'IMS_Date', 'IMS_Taxable_Value', 'IMS_CGST', 'IMS_SGST', 'IMS_IGST',
        'IMS_Action_Status', 'Action_Required',
    ],
    'Non-GST Vendors': [
        'Invoice_No', 'Vendor_Name',
        'Books_Date', 'Books_Amount', 'Books_CGST', 'Books_SGST', 'Books_IGST',
        'Reason',
    ],
}

CA_ACTION_OPTIONS = '"Claim ITC,Hold — Verify,Follow-up Vendor,Reverse ITC,Raise Amendment,Under Review,No Action"'


def get_col_fill(col_key: str) -> str | None:
    info = COLUMN_GROUPS.get(col_key)
    if not info:
        return None
    group = info[1]
    return GROUP_FILL_COLORS.get(group)


def get_display_name(col_key: str) -> str:
    info = COLUMN_GROUPS.get(col_key)
    if info:
        return info[0]
    return col_key.replace('_', ' ')




def create_vendor_summary_sheet(wb, vendor_df, summary):
    """Create Vendor Summary sheet with filing behavior and risk indicators."""
    if vendor_df is None or vendor_df.empty:
        ws = wb.create_sheet('Vendor Summary')
        ws['A1'] = 'No vendor data available'
        return

    ws = wb.create_sheet('Vendor Summary', 1)  # Insert as second sheet after Summary
    ws.freeze_panes = 'C3'

    COLORS_VS = {
        'header_bg': '1F4E79',
        'high_risk': 'FEE2E2',
        'med_risk': 'FEF9C3',
        'low_risk': 'DCFCE7',
        'col_header': 'EFF6FF',
    }

    thin = Side(style='thin', color='D1D5DB')
    border = Border(left=thin, right=thin, top=thin, bottom=thin)

    # Row 1 — Sheet label only (no duplicate report header)
    ws.merge_cells('A1:U1')
    ws['A1'] = 'Vendor Analysis Summary'
    ws['A1'].font = Font(name='Calibri', size=14, bold=True, color='FFFFFF')
    ws['A1'].fill = PatternFill('solid', fgColor='1F4E79')
    ws['A1'].alignment = Alignment(horizontal='center', vertical='center')
    ws.row_dimensions[1].height = 28

    ws.freeze_panes = 'C3'

    # Column headers row 2
    headers = list(vendor_df.columns)
    for col_idx, header in enumerate(headers, 1):
        cell = ws.cell(row=2, column=col_idx, value=header)
        cell.font = Font(name='Calibri', size=9, bold=True, color='1F4E79')
        cell.fill = PatternFill('solid', fgColor='EFF6FF')
        cell.alignment = Alignment(horizontal='center', vertical='center', wrap_text=True)
        cell.border = border
    ws.row_dimensions[2].height = 32

    # Data rows
    risk_colors = {'🔴 High': 'FEE2E2', '🟡 Medium': 'FFFBEB', '🟢 Low': 'DCFCE7'}
    for row_idx, (_, row) in enumerate(vendor_df.iterrows(), 3):
        risk = str(row.get('Risk Level', ''))
        row_color = risk_colors.get(risk, 'FFFFFF')
        for col_idx, col in enumerate(headers, 1):
            val = row[col]
            cell = ws.cell(row=row_idx, column=col_idx, value=val)
            cell.fill = PatternFill('solid', fgColor=row_color)
            cell.border = border
            cell.font = Font(name='Calibri', size=9)
            cell.alignment = Alignment(horizontal='center', vertical='center', wrap_text=True)
            # Left align text columns
            if col in ('Vendor Name', 'State', 'Filing Pattern', 'Notes', 'Risk Level'):
                cell.alignment = Alignment(horizontal='left', vertical='center', wrap_text=True)
            # Bold risk and ITC at risk
            if col in ('Risk Level', 'ITC at Risk (₹)') and float(row.get('ITC at Risk (₹)', 0) or 0) > 0:
                cell.font = Font(name='Calibri', size=9, bold=True)
        ws.row_dimensions[row_idx].height = 18

    # Column widths
    col_widths = {
        'Vendor Name':    30,
        'GSTIN':          18,
        'State':          14,
        'Total Invoices': 10,
        'Match Rate (%)': 10,
        'Missing in IMS': 12,
        'GST Mismatch':   12,
        'ITC at Risk (₹)': 15,
        'Filing Pattern': 22,
        'Risk Level':     10,
        'Notes':          50,
    }
    for col_idx, col in enumerate(headers, 1):
        ws.column_dimensions[get_column_letter(col_idx)].width = col_widths.get(col, 12)

    # Risk legend at bottom
    legend_row = len(vendor_df) + 4
    ws.cell(row=legend_row, column=1, value='Risk Legend:').font = Font(bold=True, size=9)
    for i, (label, color) in enumerate([('🔴 High — Multiple issues / High reversal rate', 'FEE2E2'),
                                          ('🟡 Medium — 1 issue or moderate delay', 'FFFBEB'),
                                          ('🟢 Low — Fully matched, no issues', 'DCFCE7')], 1):
        cell = ws.cell(row=legend_row + i, column=1, value=label)
        cell.font = Font(size=9)
        cell.fill = PatternFill('solid', fgColor=color)
        ws.merge_cells(start_row=legend_row+i, start_column=1, end_row=legend_row+i, end_column=5)



def create_vendor_history_sheet(wb, gstin: str):
    """Add Vendor History sheet from local log data."""
    try:
        from logger_service import get_vendor_trends, get_run_log
        trends = get_vendor_trends(gstin)
        runs   = get_run_log(gstin)
    except Exception:
        return

    if not trends and not runs:
        return

    from openpyxl.styles import Font, PatternFill, Alignment, Border, Side
    thin = Side(style="thin", color="D1D5DB")
    border = Border(left=thin, right=thin, top=thin, bottom=thin)

    ws = wb.create_sheet("Vendor History")

    # ── Title ──
    ws.merge_cells("A1:O1")
    ws["A1"] = "Vendor Behavior History"
    ws["A1"].font = Font(bold=True, size=14, color="FFFFFF", name="Calibri")
    ws["A1"].fill = PatternFill("solid", fgColor="1F4E79")
    ws["A1"].alignment = Alignment(horizontal="center", vertical="center")
    ws.row_dimensions[1].height = 28

    ws.merge_cells("A2:O2")
    ws["A2"] = f"GSTIN: {gstin}    |    Updated: {__import__('datetime').datetime.now().strftime('%d-%m-%Y %H:%M')}"
    ws["A2"].font = Font(size=9, color="374151", name="Calibri")
    ws["A2"].alignment = Alignment(horizontal="center", vertical="center")
    ws.row_dimensions[2].height = 16

    # ── Run Summary sub-header ──
    ws.merge_cells("A3:O3")
    ws["A3"] = "Run History"
    ws["A3"].font = Font(bold=True, size=10, color="FFFFFF", name="Calibri")
    ws["A3"].fill = PatternFill("solid", fgColor="374151")
    ws["A3"].alignment = Alignment(horizontal="left", vertical="center", indent=1)
    ws.row_dimensions[3].height = 18

    run_headers = ["Run ID", "Date & Time", "Return Period", "Books", "IMS",
                   "Matched", "Missing IMS", "Missing Books", "Match Rate", "ITC at Risk (₹)", "Date Filter"]
    for ci, h in enumerate(run_headers, 1):
        c = ws.cell(4, ci, h)
        c.font = Font(bold=True, size=9, color="FFFFFF", name="Calibri")
        c.fill = PatternFill("solid", fgColor="1F4E79")
        c.alignment = Alignment(horizontal="center", vertical="center")
        c.border = border
    ws.row_dimensions[4].height = 20

    alt1 = "EFF6FF"
    alt2 = "FFFFFF"
    for ri, run in enumerate(reversed(runs), 5):  # newest first
        bg = alt1 if ri % 2 == 0 else alt2
        row_vals = [
            run.get("run_id",""),
            run.get("timestamp",""),
            run.get("return_period",""),
            run.get("books_records", 0),
            run.get("ims_records", 0),
            run.get("fully_reconciled", 0),
            run.get("missing_ims", 0),
            run.get("missing_books", 0),
            f"{run.get('match_rate',0)}%",
            run.get("itc_at_risk", 0),
            f"{run.get('date_from','')} → {run.get('date_to','')}" if run.get("date_from") else "None",
        ]
        for ci, val in enumerate(row_vals, 1):
            c = ws.cell(ri, ci, val)
            c.fill = PatternFill("solid", fgColor=bg)
            c.font = Font(size=9, name="Calibri")
            c.alignment = Alignment(horizontal="center", vertical="center")
            c.border = border
        ws.row_dimensions[ri].height = 16

    # ── Vendor Trends ──
    trend_start = 5 + len(runs) + 2
    ws.merge_cells(f"A{trend_start}:O{trend_start}")
    ws[f"A{trend_start}"] = "Vendor Behavior Trends"
    ws[f"A{trend_start}"].font = Font(bold=True, size=10, color="FFFFFF", name="Calibri")
    ws[f"A{trend_start}"].fill = PatternFill("solid", fgColor="374151")
    ws[f"A{trend_start}"].alignment = Alignment(horizontal="left", vertical="center", indent=1)
    ws.row_dimensions[trend_start].height = 18

    trend_headers = list(trends[0].keys()) if trends else []
    hdr_row = trend_start + 1
    for ci, h in enumerate(trend_headers, 1):
        c = ws.cell(hdr_row, ci, h)
        c.font = Font(bold=True, size=9, color="FFFFFF", name="Calibri")
        c.fill = PatternFill("solid", fgColor="1F4E79")
        c.alignment = Alignment(horizontal="center", vertical="center", wrap_text=True)
        c.border = border
    ws.row_dimensions[hdr_row].height = 28

    risk_colors = {"🔴 Consistently High": "FEE2E2", "🟡 Occasionally High": "FEF9C3", "🟢 Consistently Low": "DCFCE7"}
    for ri, vendor in enumerate(trends, hdr_row + 1):
        bg = risk_colors.get(vendor.get("Overall Risk",""), "FFFFFF")
        for ci, key in enumerate(trend_headers, 1):
            val = vendor.get(key, "")
            c = ws.cell(ri, ci, val)
            c.fill = PatternFill("solid", fgColor=bg)
            c.font = Font(size=9, name="Calibri", bold=(key in ("Vendor Name","Overall Risk")))
            c.alignment = Alignment(horizontal="center", vertical="center", wrap_text=True)
            c.border = border
            if key in ("Vendor Name", "Filing Pattern", "Missing Trend", "Overall Risk"):
                c.alignment = Alignment(horizontal="left", vertical="center", wrap_text=True)
        ws.row_dimensions[ri].height = 16

    # Column widths
    ws.column_dimensions["A"].width = 22
    ws.column_dimensions["B"].width = 12
    ws.column_dimensions["C"].width = 14
    for col in ["D","E","F","G","H","I","J","K","L","M","N","O"]:
        ws.column_dimensions[col].width = 13
    ws.freeze_panes = "C5"


def create_carry_forward_sheet(wb, results_df: pd.DataFrame, summary: Dict):
    """
    Build the Carry Forward sheet — shows prior-period pending invoices
    and whether they were resolved (Now Filed) or still outstanding.
    """
    ws = wb.create_sheet(title='📋 Carry Forward')

    thin   = Side(style='thin',   color='D1D5DB')
    border = Border(left=thin, right=thin, top=thin, bottom=thin)

    cf_df = results_df[results_df['Source'] == 'Carry Forward'].copy()

    # ── Title block ────────────────────────────────────────────────────────
    ws.merge_cells('A1:J1')
    title = ws['A1']
    title.value     = '📋  Vendor Carry-Forward Tracker'
    title.font      = Font(name='Calibri', size=14, bold=True, color='FFFFFF')
    title.fill      = PatternFill('solid', fgColor='1F4E79')
    title.alignment = Alignment(horizontal='center', vertical='center')
    ws.row_dimensions[1].height = 28

    # ── KPI row ────────────────────────────────────────────────────────────
    total    = summary.get('carry_forward_total', len(cf_df))
    resolved = summary.get('carry_forward_now_filed', len(cf_df[cf_df['Status'] == 'Carry Forward — Now Filed']) if not cf_df.empty else 0)
    pending  = summary.get('carry_forward_still_pending', len(cf_df[cf_df['Status'] == 'Carry Forward — Still Pending']) if not cf_df.empty else 0)
    itc_risk = summary.get('carry_forward_itc_pending', 0)

    kpis = [
        ('Total Carry-Forward', total,                   '1F4E79', 'FFFFFF'),
        ('Now Filed ✅',         resolved,                '166534', 'DCFCE7'),
        ('Still Pending ⏳',    pending,                 'B45309', 'FEF3C7'),
        ('ITC at Risk (₹)',     f'₹{itc_risk:,.2f}',    '991B1B', 'FEE2E2'),
    ]
    for col_idx, (label, value, fg, bg) in enumerate(kpis, start=1):
        # Label row
        lc = ws.cell(row=2, column=col_idx * 2 - 1, value=label)
        lc.font      = Font(name='Calibri', size=9, color='374151')
        lc.fill      = PatternFill('solid', fgColor='F1F5F9')
        lc.alignment = Alignment(horizontal='center', vertical='center')
        lc.border    = border
        ws.merge_cells(start_row=2, start_column=col_idx*2-1, end_row=2, end_column=col_idx*2)

        vc = ws.cell(row=3, column=col_idx * 2 - 1, value=value)
        vc.font      = Font(name='Calibri', size=14, bold=True, color=fg)
        vc.fill      = PatternFill('solid', fgColor=bg)
        vc.alignment = Alignment(horizontal='center', vertical='center')
        vc.border    = border
        ws.merge_cells(start_row=3, start_column=col_idx*2-1, end_row=3, end_column=col_idx*2)
        ws.row_dimensions[3].height = 26

    # ── Table ──────────────────────────────────────────────────────────────
    headers = [
        'Status', 'Invoice No', 'Vendor Name', 'GSTIN',
        'First Missing Period', 'Months Pending',
        'Taxable Value (₹)', 'ITC at Risk (₹)',
        'Reason', 'Action Required',
    ]
    header_row = 5
    for c_idx, h in enumerate(headers, start=1):
        cell = ws.cell(row=header_row, column=c_idx, value=h)
        cell.font      = Font(name='Calibri', size=10, bold=True, color='FFFFFF')
        cell.fill      = PatternFill('solid', fgColor='1F4E79')
        cell.alignment = Alignment(horizontal='center', vertical='center', wrap_text=True)
        cell.border    = border
    ws.row_dimensions[header_row].height = 20

    # Add explanatory note row before the table
    note_row = header_row - 1
    ws.merge_cells(f'A{note_row}:J{note_row}')
    note_cell = ws.cell(row=note_row, column=1,
        value=('This sheet tracks invoices that were Missing in IMS in prior period(s). '
               '"Now Filed" = vendor has since filed on portal. '
               '"Still Pending" = still absent — ITC at risk.'))
    note_cell.font      = Font(name='Calibri', size=9, italic=True, color='374151')
    note_cell.fill      = PatternFill('solid', fgColor='EFF6FF')
    note_cell.alignment = Alignment(horizontal='left', vertical='center', wrap_text=True)
    note_cell.border    = Border(
        left=Side(style='thin', color='BFDBFE'),
        right=Side(style='thin', color='BFDBFE'),
        top=Side(style='thin', color='BFDBFE'),
        bottom=Side(style='thin', color='BFDBFE'),
    )
    ws.row_dimensions[note_row].height = 22

    if cf_df.empty:
        ws.merge_cells(f'A{header_row+1}:J{header_row+1}')
        cell = ws.cell(row=header_row+1, column=1,
            value='No prior-period carry-forward yet — this sheet populates from the second run onward.')
        cell.font      = Font(italic=True, color='888888', name='Calibri')
        cell.alignment = Alignment(horizontal='center')
    else:
        for r_idx, (_, row) in enumerate(cf_df.iterrows(), start=header_row+1):
            status    = str(row.get('Status', ''))
            fill_hex  = STATUS_COLORS.get(status, 'FFFFFF')
            row_fill  = PatternFill('solid', fgColor=fill_hex)
            itc       = float((row.get('Books_CGST', 0) or 0) +
                               (row.get('Books_SGST', 0) or 0) +
                               (row.get('Books_IGST', 0) or 0))

            values = [
                status,
                str(row.get('Invoice_No', '')),
                str(row.get('Vendor_Name', '')),
                str(row.get('Books_GSTIN', '')),
                str(row.get('First_Missing_Period', '')),
                int(row.get('Months_Pending', 1)),
                float(row.get('Books_Amount', 0) or 0),
                round(itc, 2),
                str(row.get('Reason', '')),
                str(row.get('Action_Required', '')),
            ]
            for c_idx, val in enumerate(values, start=1):
                cell = ws.cell(row=r_idx, column=c_idx, value=val)
                cell.fill      = row_fill
                cell.border    = border
                cell.font      = Font(name='Calibri', size=9)
                cell.alignment = Alignment(vertical='center', wrap_text=(c_idx >= 9))
            ws.row_dimensions[r_idx].height = 30

    # Column widths
    widths = [28, 18, 28, 18, 18, 14, 18, 16, 48, 52]
    for i, w in enumerate(widths, start=1):
        ws.column_dimensions[get_column_letter(i)].width = w

    ws.freeze_panes = f'A{header_row+1}'




def create_cancelled_sheet(wb, cancelled_df, summary: Dict):
    """
    Sheet: Cancelled Invoices
    Shows every invoice that has been fully cancelled by a vendor credit note
    of identical taxable value. ITC on these invoices MUST NOT be claimed.
    """
    ws = wb.create_sheet(title='Cancelled Invoices')
    ws.sheet_view.showGridLines = False

    thin   = Side(style='thin',   color='D1D5DB')
    med    = Side(style='medium',  color='7C3AED')
    border = Border(left=thin, right=thin, top=thin, bottom=thin)
    med_border = Border(left=med, right=med, top=med, bottom=med)

    PURPLE  = '6D28D9'
    PURPLE_L = 'EDE9FE'
    PURPLE_BG = 'F3E8FF'
    RED      = 'B91C1C'
    RED_BG   = 'FEE2E2'
    GREEN    = '166534'
    GREEN_BG = 'DCFCE7'
    NAVY     = '1F4E79'
    GREY_BG  = 'F8FAFC'

    # ── Title ──────────────────────────────────────────────────────────────────
    ws.merge_cells('A1:R1')
    tc = ws['A1']
    tc.value     = '🚫  Cancelled Invoices — Credit Note Matched'
    tc.font      = Font(name='Calibri', size=14, bold=True, color='FFFFFF')
    tc.fill      = PatternFill('solid', fgColor=PURPLE)
    tc.alignment = Alignment(horizontal='center', vertical='center')
    ws.row_dimensions[1].height = 28

    # ── Sub-header explanation ─────────────────────────────────────────────────
    ws.merge_cells('A2:R2')
    sc = ws['A2']
    sc.value = ('These invoices have been fully cancelled by a vendor credit note of equal value. '
                'Do NOT claim ITC on any row below — net ITC impact is ₹0 on each pair.')
    sc.font      = Font(name='Calibri', size=9, italic=True, color='374151')
    sc.fill      = PatternFill('solid', fgColor='EDE9FE')
    sc.alignment = Alignment(horizontal='left', vertical='center', wrap_text=True, indent=1)
    ws.row_dimensions[2].height = 22

    # ── KPI strip ─────────────────────────────────────────────────────────────
    count       = summary.get('cancelled_count', 0)
    taxable_val = summary.get('cancelled_taxable_value', 0)
    gst_val     = summary.get('cancelled_gst_value', 0)

    kpis = [
        ('Cancelled Pairs',         str(count),                     PURPLE,  PURPLE_L),
        ('Taxable Value Voided',    f'₹{taxable_val:,.2f}',         RED,     RED_BG),
        ('GST Not Claimable',       f'₹{gst_val:,.2f}',             RED,     RED_BG),
        ('Net ITC Impact',          '₹0.00',                        GREEN,   GREEN_BG),
    ]
    for col_idx, (label, value, fg, bg) in enumerate(kpis, start=1):
        sc_ = col_idx * 3 - 2   # 1, 4, 7, 10
        ec_ = sc_ + 2           # 3, 6, 9, 12
        ws.merge_cells(start_row=3, start_column=sc_, end_row=3, end_column=ec_)
        lc = ws.cell(row=3, column=sc_, value=label)
        lc.font      = Font(name='Calibri', size=9, color='374151', bold=True)
        lc.fill      = PatternFill('solid', fgColor='F1F5F9')
        lc.alignment = Alignment(horizontal='center', vertical='center')
        lc.border    = border
        ws.merge_cells(start_row=4, start_column=sc_, end_row=4, end_column=ec_)
        vc = ws.cell(row=4, column=sc_, value=value)
        vc.font      = Font(name='Calibri', size=14, bold=True, color=fg)
        vc.fill      = PatternFill('solid', fgColor=bg)
        vc.alignment = Alignment(horizontal='center', vertical='center')
        vc.border    = border
    ws.row_dimensions[3].height = 14
    ws.row_dimensions[4].height = 24

    # ── Spacer ─────────────────────────────────────────────────────────────────
    ws.row_dimensions[5].height = 6

    # ── Table headers ──────────────────────────────────────────────────────────
    # Split into two colour zones: invoice side (blue) and CN side (purple)
    inv_headers = [
        'Invoice No', 'Vendor Name', 'GSTIN', 'Invoice Date',
        'Taxable Value (₹)', 'CGST (₹)', 'SGST (₹)', 'IGST (₹)', 'Total GST (₹)',
    ]
    cn_headers = [
        'Credit Note No', 'CN Date',
        'CN Taxable (₹)', 'CN CGST (₹)', 'CN SGST (₹)', 'CN IGST (₹)', 'CN GST (₹)',
    ]
    action_headers = ['Net ITC (₹)', 'CA Action']

    all_headers = inv_headers + cn_headers + action_headers
    HEADER_BG = {
        range(1, len(inv_headers)+1):                          ('1D4ED8', 'DBEAFE'),
        range(len(inv_headers)+1, len(inv_headers)+len(cn_headers)+1): (PURPLE, PURPLE_L),
        range(len(inv_headers)+len(cn_headers)+1, len(all_headers)+1): ('166534', 'DCFCE7'),
    }

    HDR_ROW = 6
    for col_idx, h in enumerate(all_headers, 1):
        # Determine bg/fg
        bg_col, fg_col = NAVY, 'FFFFFF'
        if col_idx <= len(inv_headers):
            bg_col, fg_col = '1D4ED8', 'FFFFFF'
        elif col_idx <= len(inv_headers) + len(cn_headers):
            bg_col, fg_col = PURPLE, 'FFFFFF'
        else:
            bg_col, fg_col = '166534', 'FFFFFF'

        cell = ws.cell(row=HDR_ROW, column=col_idx, value=h)
        cell.font      = Font(name='Calibri', size=9, bold=True, color=fg_col)
        cell.fill      = PatternFill('solid', fgColor=bg_col)
        cell.alignment = Alignment(horizontal='center', vertical='center', wrap_text=True)
        cell.border    = border
    ws.row_dimensions[HDR_ROW].height = 28

    # ── Sub-header zone labels ─────────────────────────────────────────────────
    # Row 5 — zone labels spanning the column groups
    ws.merge_cells(start_row=5, start_column=1,
                   end_row=5, end_column=len(inv_headers))
    zone_inv = ws.cell(row=5, column=1, value='INVOICE DETAILS')
    zone_inv.font      = Font(name='Calibri', size=8, bold=True, color='1D4ED8')
    zone_inv.fill      = PatternFill('solid', fgColor='DBEAFE')
    zone_inv.alignment = Alignment(horizontal='center', vertical='center')

    ws.merge_cells(start_row=5, start_column=len(inv_headers)+1,
                   end_row=5, end_column=len(inv_headers)+len(cn_headers))
    zone_cn = ws.cell(row=5, column=len(inv_headers)+1, value='CREDIT NOTE DETAILS')
    zone_cn.font       = Font(name='Calibri', size=8, bold=True, color=PURPLE)
    zone_cn.fill       = PatternFill('solid', fgColor=PURPLE_L)
    zone_cn.alignment  = Alignment(horizontal='center', vertical='center')

    ws.merge_cells(start_row=5, start_column=len(inv_headers)+len(cn_headers)+1,
                   end_row=5, end_column=len(all_headers))
    zone_act = ws.cell(row=5, column=len(inv_headers)+len(cn_headers)+1, value='CA ACTION')
    zone_act.font      = Font(name='Calibri', size=8, bold=True, color='166534')
    zone_act.fill      = PatternFill('solid', fgColor='DCFCE7')
    zone_act.alignment = Alignment(horizontal='center', vertical='center')
    ws.row_dimensions[5].height = 14

    # ── Data rows ──────────────────────────────────────────────────────────────
    if cancelled_df is None or cancelled_df.empty:
        ws.merge_cells(f'A{HDR_ROW+1}:R{HDR_ROW+1}')
        empty = ws.cell(row=HDR_ROW+1, column=1,
                        value='No cancelled invoice pairs found for this period.')
        empty.font      = Font(italic=True, color='888888', name='Calibri')
        empty.alignment = Alignment(horizontal='center')
        ws.row_dimensions[HDR_ROW+1].height = 20
    else:
        col_keys = [
            'Invoice_No', 'Vendor_Name', 'GSTIN', 'Invoice_Date',
            'Taxable_Value', 'CGST', 'SGST', 'IGST', 'Total_GST',
            'CN_No', 'CN_Date',
            'CN_Taxable_Value', 'CN_CGST', 'CN_SGST', 'CN_IGST', 'CN_Total_GST',
            'Net_ITC_Impact', 'CA_Action',
        ]
        for r_idx, (_, row) in enumerate(cancelled_df.iterrows(), start=HDR_ROW+1):
            alt_bg = 'FDF4FF' if r_idx % 2 == 0 else 'FFFFFF'
            for c_idx, key in enumerate(col_keys, 1):
                val  = row.get(key, '')
                cell = ws.cell(row=r_idx, column=c_idx, value=val)
                # Zone colouring
                if c_idx <= len(inv_headers):
                    fill_bg = alt_bg
                elif c_idx <= len(inv_headers) + len(cn_headers):
                    fill_bg = 'FAF5FF' if r_idx % 2 == 0 else 'F5F3FF'
                else:
                    fill_bg = 'F0FDF4' if str(val) == '₹0.00' or val == 0.0 else alt_bg

                cell.fill      = PatternFill('solid', fgColor=fill_bg)
                cell.border    = border
                cell.font      = Font(name='Calibri', size=9)
                cell.alignment = Alignment(vertical='center',
                                           horizontal='right' if c_idx > 4 else 'left',
                                           wrap_text=(c_idx == len(all_headers)))
                # Bold CA Action column
                if c_idx == len(all_headers):
                    cell.font = Font(name='Calibri', size=9, bold=True, color='B91C1C')
            ws.row_dimensions[r_idx].height = 18

    # ── Column widths ──────────────────────────────────────────────────────────
    col_widths = [
        16, 28, 18, 14,  # Invoice No, Vendor, GSTIN, Date
        14, 10, 10, 10, 12,  # Taxable, CGST, SGST, IGST, Total GST
        16, 12,  # CN No, CN Date
        14, 10, 10, 10, 12,  # CN Taxable, CN CGST/SGST/IGST/Total
        12, 48,  # Net ITC, CA Action
    ]
    for i, w in enumerate(col_widths, 1):
        ws.column_dimensions[get_column_letter(i)].width = w

    ws.freeze_panes = f'A{HDR_ROW+1}'


def generate_excel_report(results_df: pd.DataFrame, summary: Dict) -> bytes:
    wb = Workbook()
    default_sheet = wb.active
    wb.remove(default_sheet)

    # Sheet 1 — Executive Summary (always first — CFO / auditor facing)
    _create_gst_exec_summary(wb, summary)

    # Exclude carry-forward rows from standard status sheets — they get their own sheet
    results_df_std = results_df[~results_df['Source'].eq('Carry Forward')].copy() \
        if 'Source' in results_df.columns else results_df.copy()

    sheets_config = [
        ('Matched',             results_df_std[results_df_std['Status'] == 'Fully Reconciled']),
        ('Missing in IMS',      results_df_std[results_df_std['Status'] == 'Missing in IMS']),
        ('Missing in Books',    results_df_std[results_df_std['Status'] == 'Missing in Books']),
        ('Issues & Mismatches', results_df_std[results_df_std['Status'].isin([
            'GST Amount Mismatch', 'Tax Type Mismatch', 'Date Difference'])]),
        ('Non-GST Vendors',     results_df_std[results_df_std['Status'] == 'Non-GST Vendor']),
        ('Cancelled',           results_df_std[results_df_std['Status'] == 'Cancelled — Credit Note Issued']),
    ]

    for sheet_name, sheet_df in sheets_config:
        ws = wb.create_sheet(title=sheet_name[:31])

        if len(sheet_df) > 0:
            report_columns = SHEET_COLUMNS.get(sheet_name, list(sheet_df.columns))
            available_cols = [c for c in report_columns if c in sheet_df.columns or c == 'CA_Action']

            # Build sheet data
            sheet_data = pd.DataFrame()
            for col in available_cols:
                if col == 'CA_Action':
                    sheet_data['CA_Action'] = ''
                elif col in sheet_df.columns:
                    sheet_data[col] = sheet_df[col].values

            # Convert dates
            for col in sheet_data.columns:
                if 'Date' in col:
                    sheet_data[col] = pd.to_datetime(sheet_data[col], errors='coerce').dt.strftime('%d-%m-%Y').fillna('')

            add_sheet_with_grouping(ws, sheet_data, available_cols, sheet_name)
        else:
            ws.append(['No records in this category'])
            ws['A1'].font = Font(italic=True, color='888888')

    # Summary sheet
    ws_summary = wb.create_sheet(title='Summary')
    create_summary_sheet(ws_summary, summary)
    wb.move_sheet(ws_summary, offset=-len(wb.sheetnames) + 1)

    # Vendor Summary sheet — place before Non-GST Vendors (2nd to last)
    vendor_df = summary.get('vendor_summary')
    if vendor_df is not None and not vendor_df.empty:
        create_vendor_summary_sheet(wb, vendor_df, summary)
        # Move Vendor Summary to position before Non-GST Vendors
        sheets = wb.sheetnames
        if 'Vendor Summary' in sheets and 'Non-GST Vendors' in sheets:
            non_gst_idx = sheets.index('Non-GST Vendors')
            vs_idx = sheets.index('Vendor Summary')
            offset = non_gst_idx - vs_idx - 1
            if offset != 0:
                wb.move_sheet('Vendor Summary', offset=offset)

    # Carry Forward sheet — always created, empty state handled inside
    create_carry_forward_sheet(wb, results_df, summary)

    # Cancelled Invoices sheet — invoice + credit note pairs of equal value
    cancelled_df = summary.get('cancelled_pairs_df')
    if cancelled_df is None:
        import pandas as _pd2
        cancelled_df = _pd2.DataFrame()
    create_cancelled_sheet(wb, cancelled_df, summary)

    output = io.BytesIO()
    wb.save(output)
    output.seek(0)
    return output.getvalue()


def add_sheet_with_grouping(ws, sheet_data: pd.DataFrame, col_keys: list, sheet_name: str):
    """Add DataFrame to sheet with column group shading, CA dropdown, freeze panes."""

    thin = Side(style='thin', color='D1D5DB')
    border = Border(left=thin, right=thin, top=thin, bottom=thin)

    numeric_display_names = {
        get_display_name(k) for k in [
            'Books_Amount', 'IMS_Taxable_Value', 'Amount_Diff',
            'Books_CGST', 'IMS_CGST', 'CGST_Diff',
            'Books_SGST', 'IMS_SGST', 'SGST_Diff',
            'Books_IGST', 'IMS_IGST', 'IGST_Diff',
        ]
    }

    # --- GROUP HEADER ROW (row 1) ---
    group_fills = {
        'key':    PatternFill('solid', fgColor='1F4E79'),
        'books':  PatternFill('solid', fgColor='1D4ED8'),
        'portal': PatternFill('solid', fgColor='374151'),
        'diff':   PatternFill('solid', fgColor='B45309'),
        'action': PatternFill('solid', fgColor='166534'),
    }
    group_labels = {
        'key': '', 'books': 'BOOKS', 'portal': 'GST PORTAL',
        'diff': 'DIFFERENCE', 'action': 'CA ACTION'
    }
    # Track how many action groups we've seen to label second one differently
    _action_group_count = 0

    # Write group header
    prev_group = None
    group_start_col = 1
    col_group_list = []
    for col_key in col_keys:
        info = COLUMN_GROUPS.get(col_key)
        group = info[1] if info else 'key'
        col_group_list.append(group)

    # Merge group header cells
    for idx, (col_key, group) in enumerate(zip(col_keys, col_group_list), 1):
        cell = ws.cell(row=1, column=idx)
        cell.fill = group_fills.get(group, group_fills['key'])
        cell.font = Font(color='FFFFFF', bold=True, size=9)
        cell.alignment = Alignment(horizontal='center', vertical='center')
        cell.border = border

    # Write group labels by merging
    i = 0
    while i < len(col_group_list):
        group = col_group_list[i]
        j = i
        while j < len(col_group_list) and col_group_list[j] == group:
            j += 1
        # Merge from i+1 to j (1-indexed)
        if j - i > 1:
            ws.merge_cells(start_row=1, start_column=i+1, end_row=1, end_column=j)
        label_cell = ws.cell(row=1, column=i+1)
        if group == 'action':
            _action_group_count += 1
            label_cell.value = 'CA ACTION' if _action_group_count == 1 else 'RECOMMENDED ACTION'
        else:
            label_cell.value = group_labels.get(group, '')
        label_cell.fill = group_fills.get(group, group_fills['key'])
        label_cell.font = Font(color='FFFFFF', bold=True, size=9, name='Calibri')
        label_cell.alignment = Alignment(horizontal='center', vertical='center')
        i = j

    ws.row_dimensions[1].height = 18

    # --- COLUMN HEADER ROW (row 2) ---
    header_fill = PatternFill('solid', fgColor='1F4E79')
    for idx, col_key in enumerate(col_keys, 1):
        cell = ws.cell(row=2, column=idx)
        cell.value = get_display_name(col_key)
        cell.fill = header_fill
        cell.font = Font(color='FFFFFF', bold=True, size=10, name='Calibri')
        cell.alignment = Alignment(horizontal='center', vertical='center', wrap_text=True)
        cell.border = border
    ws.row_dimensions[2].height = 30

    # --- DATA ROWS ---
    display_names = [get_display_name(k) for k in col_keys]
    row_color = STATUS_COLORS.get(sheet_name, COLORS['green'])

    # CA Action dropdown column index
    ca_action_col_idx = None
    if 'CA_Action' in col_keys:
        ca_action_col_idx = col_keys.index('CA_Action') + 1

    # Add data validation for CA Action dropdown
    if ca_action_col_idx:
        dv = DataValidation(
            type='list',
            formula1=CA_ACTION_OPTIONS,
            allow_blank=True,
            showDropDown=False
        )
        dv.sqref = f"{get_column_letter(ca_action_col_idx)}3:{get_column_letter(ca_action_col_idx)}10000"
        ws.add_data_validation(dv)

    for row_idx, (_, row) in enumerate(sheet_data.iterrows(), 3):
        for col_idx, col_key in enumerate(col_keys, 1):
            display_name = get_display_name(col_key)
            group = col_group_list[col_idx - 1]
            fill_color = GROUP_FILL_COLORS.get(group)

            cell = ws.cell(row=row_idx, column=col_idx)

            # Set value
            if col_key == 'CA_Action':
                # Smart pre-fill based on sheet/status
                status = str(sheet_data.get('Status', pd.Series(dtype=str)).iloc[row_idx-3] 
                             if 'Status' in sheet_data.columns else '').strip() \
                             if 'Status' in sheet_data.columns else ''
                prefill_map = {
                    'Fully Reconciled':   'Claim ITC',
                    'Missing in IMS':     'Follow-up Vendor',
                    'Missing in Books':   'Hold — Verify',
                    'GST Amount Mismatch':'Raise Amendment',
                    'Tax Type Mismatch':  'Raise Amendment',
                    'Date Difference':    'Hold — Verify',
                    'Non-GST Vendor':     'No Action',
                }
                # Use sheet_name to pre-fill when status col absent
                sheet_prefill = {
                    'Matched':              'Claim ITC',
                    'Missing in IMS':       'Follow-up Vendor',
                    'Missing in Books':     'Hold — Verify',
                    'Issues & Mismatches':  'Raise Amendment',
                    'Non-GST Vendors':      'No Action',
                }
                cell.value = prefill_map.get(status) or sheet_prefill.get(sheet_name, '')
            else:
                val = row.get(col_key, row.get(display_name, ''))
                if pd.isna(val) if hasattr(val, '__class__') and val.__class__.__name__ in ['float', 'NaT'] else False:
                    cell.value = ''
                else:
                    cell.value = val if str(val) not in ['nan', 'NaT', 'None'] else ''

            # Fill
            if fill_color:
                cell.fill = PatternFill('solid', fgColor=fill_color)
            else:
                cell.fill = PatternFill('solid', fgColor='FFFFFF')

            cell.border = border
            cell.font = Font(size=10, name='Calibri')

            # Alignment
            if display_name in numeric_display_names:
                cell.alignment = Alignment(horizontal='right')
                try:
                    if cell.value != '' and cell.value is not None:
                        cell.number_format = '#,##0.00'
                except:
                    pass
            elif col_key in ['CA_Action']:
                cell.alignment = Alignment(horizontal='center')
                cell.font = Font(size=10, name='Calibri', color='166534', bold=True)
            else:
                cell.alignment = Alignment(horizontal='left', vertical='center')

        ws.row_dimensions[row_idx].height = 16

    # --- COLUMN WIDTHS ---
    width_map = {
        'Invoice_No': 20, 'Vendor_Name': 28,
        'Books_Date': 16, 'IMS_Date': 16,
        'Books_Amount': 18, 'IMS_Taxable_Value': 18,
        'Books_CGST': 14, 'Books_SGST': 14, 'Books_IGST': 14,
        'IMS_CGST': 14, 'IMS_SGST': 14, 'IMS_IGST': 14,
        'Amount_Diff': 16, 'CGST_Diff': 12, 'SGST_Diff': 12, 'IGST_Diff': 12,
        'IMS_Action_Status': 18, 'Reason': 30, 'Action_Required': 28, 'CA_Action': 20,
    }
    for idx, col_key in enumerate(col_keys, 1):
        ws.column_dimensions[get_column_letter(idx)].width = width_map.get(col_key, 16)

    # --- FREEZE PANES (below group header + col header, after Invoice No + Vendor) ---
    ws.freeze_panes = 'C3'


def create_summary_sheet(ws, summary: Dict):
    """Create summary sheet with filing readiness indicator."""

    thin = Side(style='thin', color='D1D5DB')
    border = Border(left=thin, right=thin, top=thin, bottom=thin)

    # ── Title block ──────────────────────────────────────────
    ws.merge_cells('A1:F1')
    # Row 1 — Title (unmerge any existing first)
    for mr in list(ws.merged_cells.ranges):
        ws.unmerge_cells(str(mr))
    ws.merge_cells('A1:L1')
    ws['A1'] = 'GST Reconciliation Report'
    ws['A1'].font = Font(bold=True, size=18, name='Calibri', color='FFFFFF')
    ws['A1'].fill = PatternFill('solid', fgColor='1F4E79')
    ws['A1'].alignment = Alignment(horizontal='center', vertical='center')
    ws.row_dimensions[1].height = 36

    # Row 2 — GSTIN | Company | Return Period (split into 3 labelled cells)
    gstin   = summary.get('gstin', '—') or '—'
    period  = summary.get('return_period', '—') or '—'
    company = summary.get('company', '—') or '—'
    generated = summary.get('generated_on', datetime.now().strftime('%d-%m-%Y %H:%M')) or '—'

    info_cells = [
        (1, 2,  f'GSTIN',         gstin,    '1D4ED8', 'DBEAFE'),
        (3, 4,  'Company',        company,  '374151', 'F1F5F9'),
        (5, 6,  'Return Period',  period,   '166534', 'DCFCE7'),
        (7, 8,  'Generated',      generated,'6B7280', 'F8FAFC'),
    ]
    ws.row_dimensions[2].height = 14
    ws.row_dimensions[3].height = 20
    for (sc_, ec_, label, value, fg, bg) in info_cells:
        ws.merge_cells(start_row=2, start_column=sc_, end_row=2, end_column=ec_)
        lc = ws.cell(row=2, column=sc_, value=label)
        lc.font = Font(size=8, name='Calibri', color=fg, bold=True)
        lc.fill = PatternFill('solid', fgColor=bg)
        lc.alignment = Alignment(horizontal='center', vertical='center')
        lc.border = border

        ws.merge_cells(start_row=3, start_column=sc_, end_row=3, end_column=ec_)
        vc = ws.cell(row=3, column=sc_, value=value)
        vc.font = Font(size=9, name='Calibri', color=fg, bold=True)
        vc.fill = PatternFill('solid', fgColor=bg)
        vc.alignment = Alignment(horizontal='center', vertical='center')
        vc.border = border

    # Row 4 — Books / Portal counts summary line
    books_records = summary.get('books_records', 0)
    ims_records   = summary.get('ims_total_records', 0)
    sc = summary.get('status_counts', {})
    ims_matched      = (sc.get('Fully Reconciled', 0) + sc.get('GST Amount Mismatch', 0) +
                        sc.get('Tax Type Mismatch', 0) + sc.get('Date Difference', 0))
    ims_not_in_books = sc.get('Missing in Books', 0)
    ws.merge_cells('A4:H4')
    ws['A4'] = (f'📚 Books: {books_records} invoices   '
                f'·   🏛 Portal: {ims_records} invoices   '
                f'·   ✅ Matched: {ims_matched}   '
                f'·   ⚠ Missing in Books: {ims_not_in_books}')
    ws['A4'].font = Font(size=9, name='Calibri', color='6B7280')
    ws['A4'].fill = PatternFill('solid', fgColor='F8FAFC')
    ws['A4'].alignment = Alignment(horizontal='center', vertical='center')
    ws['A4'].border = border
    ws.row_dimensions[4].height = 16

    # Row 5 — Thin accent line
    ws.merge_cells('A5:H5')
    for col in range(1, 9):
        ws.cell(row=5, column=col).fill = PatternFill('solid', fgColor='1F4E79')
    ws.row_dimensions[5].height = 5

    # Column widths
    col_widths = {'A': 28, 'B': 12, 'C': 22, 'D': 13, 'E': 24, 'F': 13, 'G': 13, 'H': 13}
    for col, w in col_widths.items():
        ws.column_dimensions[col].width = w

    # ── KPI Cards row (row 5–8) ───────────────────────────────
    status_counts = summary.get('status_counts', {})
    status_values = summary.get('status_values', {})

    reconciled = status_counts.get('Fully Reconciled', 0)
    gst_diff = status_counts.get('GST Amount Mismatch', 0)
    missing_ims = status_counts.get('Missing in IMS', 0)
    missing_books = status_counts.get('Missing in Books', 0)
    non_gst = status_counts.get('Non-GST Vendor', 0)
    date_diff = status_counts.get('Date Difference', 0)

    gst_vendor_total = reconciled + gst_diff + status_counts.get('Tax Type Mismatch', 0) + missing_ims + date_diff
    match_rate = round((reconciled / gst_vendor_total * 100), 1) if gst_vendor_total > 0 else 0
    itc_risk = status_values.get('Missing in IMS', {}).get('gst', 0)
    filing_ready = '✅ YES' if missing_ims == 0 and gst_diff == 0 else '⚠ REVIEW NEEDED'
    filing_color = '166534' if missing_ims == 0 and gst_diff == 0 else 'B45309'

    kpis = [
        ('Match Rate',        f'{match_rate}%',              '1D4ED8', 'DBEAFE'),
        ('ITC at Risk (GST)', f'₹{itc_risk:,.2f}',          'B91C1C', 'FEE2E2'),
        ('Missing in IMS',    str(missing_ims),              'B45309', 'FEF9C3'),
        ('Filing Readiness',  filing_ready,                  filing_color, 'F0FDF4'),
    ]

    ws.row_dimensions[6].height = 14
    ws.row_dimensions[7].height = 32
    ws.row_dimensions[8].height = 8

    kpi_cols = [(1,2), (3,4), (5,6), (7,8)]
    for (start_col, end_col), (label, value, text_color, bg_color) in zip(kpi_cols, kpis):
        # Label row 6
        ws.merge_cells(start_row=6, start_column=start_col, end_row=6, end_column=end_col)
        label_cell = ws.cell(row=6, column=start_col, value=label)
        label_cell.font = Font(size=9, name='Calibri', color='6B7280', bold=True)
        label_cell.fill = PatternFill('solid', fgColor=bg_color)
        label_cell.alignment = Alignment(horizontal='center', vertical='center')
        label_cell.border = border

        # Value row 7 (larger, single row)
        ws.merge_cells(start_row=7, start_column=start_col, end_row=7, end_column=end_col)
        value_cell = ws.cell(row=7, column=start_col, value=value)
        value_cell.font = Font(size=18, name='Calibri', color=text_color, bold=True)
        value_cell.fill = PatternFill('solid', fgColor=bg_color)
        value_cell.alignment = Alignment(horizontal='center', vertical='center')
        value_cell.border = border

    # ── Detail table ─────────────────────────────────────────
    ws.row_dimensions[9].height = 6

    headers = ['Category', 'Count', 'Taxable Value (₹)', 'GST at Stake (₹)', 'Action']
    for col_idx, h in enumerate(headers, 1):
        cell = ws.cell(row=9, column=col_idx, value=h)
        cell.fill = PatternFill('solid', fgColor='1F4E79')
        cell.font = Font(color='FFFFFF', bold=True, size=10, name='Calibri')
        cell.alignment = Alignment(horizontal='center', vertical='center')
        cell.border = border
    ws.row_dimensions[9].height = 22

    tax_mismatch = status_counts.get('Tax Type Mismatch', 0)
    ims_matched_total = reconciled + gst_diff + tax_mismatch + date_diff

    rows_data = [
        ('Fully Reconciled',    reconciled,        STATUS_COLORS['Fully Reconciled'],    'No action required'),
        ('Tax Type Mismatch',   tax_mismatch,      STATUS_COLORS['Tax Type Mismatch'],   'Verify Place of Supply'),
        ('GST Amount Mismatch', gst_diff,          STATUS_COLORS['GST Amount Mismatch'], 'Raise amendment'),
        ('Date Difference',     date_diff,         STATUS_COLORS['Date Difference'],     'Verify invoice date'),
        ('Missing in IMS',      missing_ims,       STATUS_COLORS['Missing in IMS'],      'Follow-up vendor'),
        ('Missing in Books',    missing_books,     STATUS_COLORS['Missing in Books'],    'Verify in ERP'),
        ('Non-GST Vendor',      non_gst,           STATUS_COLORS['Non-GST Vendor'],      'No action required'),
        ('Cancelled — Credit Note Issued',
                                status_counts.get('Cancelled — Credit Note Issued', 0),
                                STATUS_COLORS.get('Cancelled — Credit Note Issued', 'F3E8FF'),
                                'Do NOT claim ITC — see Cancelled Invoices sheet'),
    ]

    for i, (label, count, color, action) in enumerate(rows_data, 10):
        taxable = status_values.get(label, {}).get('taxable', 0)
        gst = status_values.get(label, {}).get('gst', 0)
        row_data = [label, count, round(taxable, 2), round(gst, 2), action]
        for col_idx, val in enumerate(row_data, 1):
            cell = ws.cell(row=i, column=col_idx, value=val)
            cell.fill = PatternFill('solid', fgColor=color)
            cell.border = border
            cell.font = Font(size=10, name='Calibri')
            if col_idx in [2, 3, 4]:
                cell.number_format = '#,##0.00' if col_idx > 2 else 'General'
                cell.alignment = Alignment(horizontal='right')
            else:
                cell.alignment = Alignment(horizontal='left')
        ws.row_dimensions[i].height = 18

    # Total row
    total_row = 10 + len(rows_data)
    ws.cell(row=total_row, column=1, value='TOTAL')
    ws.cell(row=total_row, column=2, value=sum(r[1] for r in rows_data))
    for col in range(1, 6):
        cell = ws.cell(row=total_row, column=col)
        cell.font = Font(bold=True, size=10, name='Calibri')
        cell.fill = PatternFill('solid', fgColor='E5E7EB')
        cell.border = border
    ws.row_dimensions[total_row].height = 20

    # ── Key Metrics + Portal Breakdown (rows 19-26) ──────────────
    extra_row = total_row + 2
    thin = Side(style='thin', color='D1D5DB')
    med  = Side(style='medium', color='1F4E79')
    box_border = Border(left=med, right=med, top=med, bottom=med)
    inner_border = Border(left=thin, right=thin, top=thin, bottom=thin)

    # Section 1 header — Key Metrics
    ws.merge_cells(start_row=extra_row-1, start_column=1, end_row=extra_row-1, end_column=5)
    hdr1 = ws.cell(row=extra_row-1, column=1, value='Key Metrics')
    hdr1.font = Font(bold=True, size=9, color='FFFFFF', name='Calibri')
    hdr1.fill = PatternFill('solid', fgColor='1F4E79')
    hdr1.alignment = Alignment(horizontal='center', vertical='center')
    ws.row_dimensions[extra_row-1].height = 16

    metrics = [
        ('Match Rate',                f'{match_rate}%',          'DBEAFE', '1D4ED8'),
        ('ITC at Risk (Missing IMS)', f'₹{itc_risk:,.2f}',      'FEE2E2', 'B91C1C'),
        ('Ready for Filing',          filing_ready,               'F0FDF4' if filing_ready.startswith('✅') else 'FFFBEB',
                                                                  '166534' if filing_ready.startswith('✅') else 'B45309'),
    ]
    for offset, (label, value, bg, fg) in enumerate(metrics):
        r = extra_row + offset
        # Label cell A
        ws.merge_cells(start_row=r, start_column=1, end_row=r, end_column=3)
        lc = ws.cell(row=r, column=1, value=label)
        lc.font = Font(bold=True, size=9, name='Calibri', color='374151')
        lc.fill = PatternFill('solid', fgColor='F8FAFC')
        lc.alignment = Alignment(horizontal='left', vertical='center', indent=1)
        lc.border = inner_border
        # Value cell D:E
        ws.merge_cells(start_row=r, start_column=4, end_row=r, end_column=5)
        vc = ws.cell(row=r, column=4, value=value)
        vc.font = Font(bold=True, size=10, name='Calibri', color=fg)
        vc.fill = PatternFill('solid', fgColor=bg)
        vc.alignment = Alignment(horizontal='center', vertical='center')
        vc.border = inner_border
        ws.row_dimensions[r].height = 18

    # Spacer row
    ws.row_dimensions[extra_row + 3].height = 6

    # Section 2 header — GST Portal Breakdown
    ims_total = summary.get('ims_total_records', 0)
    ims_m  = reconciled + gst_diff + status_counts.get('Tax Type Mismatch', 0) + date_diff
    ims_nb = missing_books
    note_row = extra_row + 4

    ws.merge_cells(start_row=note_row, start_column=1, end_row=note_row, end_column=5)
    hdr2 = ws.cell(row=note_row, column=1, value='GST Portal Invoice Breakdown')
    hdr2.font = Font(bold=True, size=9, color='FFFFFF', name='Calibri')
    hdr2.fill = PatternFill('solid', fgColor='1F4E79')
    hdr2.alignment = Alignment(horizontal='center', vertical='center')
    ws.row_dimensions[note_row].height = 16

    breakdown = [
        ('Portal invoices matched to Books:', ims_m,     'DCFCE7', '166534'),
        ('Portal invoices not in Books:',     ims_nb,    'FEF9C3', 'B45309'),
        ('Total Portal invoices:',            ims_total, 'EFF6FF', '1D4ED8'),
    ]
    for offset, (label, value, bg, fg) in enumerate(breakdown):
        r = note_row + 1 + offset
        ws.merge_cells(start_row=r, start_column=1, end_row=r, end_column=3)
        lc = ws.cell(row=r, column=1, value=label)
        lc.font = Font(size=9, name='Calibri', color='374151')
        lc.fill = PatternFill('solid', fgColor='F8FAFC')
        lc.alignment = Alignment(horizontal='left', vertical='center', indent=1)
        lc.border = inner_border
        ws.merge_cells(start_row=r, start_column=4, end_row=r, end_column=5)
        vc = ws.cell(row=r, column=4, value=value)
        vc.font = Font(bold=True, size=10, name='Calibri', color=fg)
        vc.fill = PatternFill('solid', fgColor=bg)
        vc.alignment = Alignment(horizontal='center', vertical='center')
        vc.border = inner_border
        ws.row_dimensions[r].height = 18

    # ── Donut Chart ───────────────────────────────────────────
    from openpyxl.chart import DoughnutChart
    donut = DoughnutChart()
    donut.title = 'Reconciliation Status'
    donut.style = 26
    donut.holeSize = 45

    labels = Reference(ws, min_col=1, min_row=10, max_row=10 + len(rows_data) - 1)
    data = Reference(ws, min_col=2, min_row=9, max_row=9 + len(rows_data))
    donut.add_data(data, titles_from_data=True)
    donut.set_categories(labels)

    slice_colors = ['00B050', 'FF0000', 'FF9900', '0070C0', 'A6A6A6', 'FFD700']
    for i, color in enumerate(slice_colors):
        pt = DataPoint(idx=i, explosion=3)
        pt.graphicalProperties.solidFill = color
        donut.series[0].dPt.append(pt)

    donut.legend.position = 'r'
    ws.add_chart(donut, 'F9')
    # Set chart size to span F9:M27 using TwoCellAnchor
    from openpyxl.drawing.spreadsheet_drawing import TwoCellAnchor, AnchorMarker
    from openpyxl.drawing.xdr import XDRPositiveSize2D
    # Remove the OneCellAnchor just added and replace with TwoCellAnchor
    chart_drawing = ws._charts[-1]
    # F=col5(idx), M=col12(idx), row9=idx8, row27=idx26
    chart_drawing.anchor = TwoCellAnchor()
    chart_drawing.anchor._from = AnchorMarker(col=5, colOff=0, row=8, rowOff=0)
    chart_drawing.anchor.to   = AnchorMarker(col=12, colOff=0, row=26, rowOff=0)

    # Column widths
    ws.column_dimensions['A'].width = 28
    ws.column_dimensions['B'].width = 12
    ws.column_dimensions['C'].width = 22
    ws.column_dimensions['D'].width = 22
    ws.column_dimensions['E'].width = 24

    # ── Creator branding ─────────────────────────────────────
    brand_row = note_row + 8
    ws.merge_cells(start_row=brand_row, start_column=1, end_row=brand_row, end_column=12)
    ws.cell(row=brand_row, column=1).fill = PatternFill('solid', fgColor='1F4E79')
    ws.row_dimensions[brand_row].height = 6

    for r, text, clr, sz, bold in [
        (brand_row+1, 'FinRecon', 'FFFFFF', 12, True),
        (brand_row+2, 'FinRecon — Financial Reconciliation Suite', 'BAD4F0', 10, False),
        (brand_row+3, 'Financial Reconciliation Suite', 'BAD4F0', 9, False),
        (brand_row+4, '© 2026 FinRecon · All rights reserved', '7BA9D0', 9, False),
    ]:
        ws.merge_cells(start_row=r, start_column=1, end_row=r, end_column=12)
        cell = ws.cell(row=r, column=1, value=text)
        cell.font = Font(name='Calibri', size=sz, bold=bold, color=clr)
        cell.fill = PatternFill('solid', fgColor='1F4E79')
        cell.alignment = Alignment(horizontal='center', vertical='center')
        ws.row_dimensions[r].height = 16


def generate_csv_report(results_df: pd.DataFrame, filter_status: str = None) -> str:
    df = results_df.copy()
    if filter_status and filter_status != 'All':
        df = df[df['Status'] == filter_status]
    csv_columns = [
        'Invoice_No', 'Vendor_Name', 'Books_Amount', 'IMS_Taxable_Value',
        'Amount_Diff', 'Status', 'GST_Status', 'Reason', 'Action_Required'
    ]
    available_cols = [c for c in csv_columns if c in df.columns]
    return df[available_cols].to_csv(index=False)
