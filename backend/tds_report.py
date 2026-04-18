"""
tds_report.py — Module 04: TDS/TCS Reconciliation Excel Report Generator

Produces a multi-sheet workbook:
  Sheet 1: Summary
  Sheet 2: All Results (full detail)
  Sheet 3: High Priority (Flags = HIGH)
  Sheet 4: Missing in Books
  Sheet 5: Missing in 26AS
  Sheet 6: TDS Mismatches
"""
from __future__ import annotations
import io
from datetime import datetime
from typing import Dict, IO, Union

import pandas as pd
from openpyxl import Workbook
from openpyxl.styles import (
    Font, PatternFill, Alignment, Border, Side,
    numbers as xl_numbers
)
from openpyxl.utils import get_column_letter

# ── Colour palette (matches existing FinRecon reports) ───────────────────────
C_HEADER_DARK  = "1F3864"   # Dark navy — sheet headers
C_HEADER_MID   = "2E75B6"   # Mid blue — sub-headers
C_GREEN        = "E2EFDA"   # Light green — matched
C_RED          = "FCE4D6"   # Light red — missing / mismatch
C_YELLOW       = "FFF2CC"   # Light yellow — medium flags
C_ORANGE       = "F4B942"   # Orange — HIGH flags
C_WHITE        = "FFFFFF"
C_LIGHT_GREY   = "F2F2F2"

THIN_BORDER = Border(
    left   = Side(style="thin"),
    right  = Side(style="thin"),
    top    = Side(style="thin"),
    bottom = Side(style="thin"),
)

INR_FORMAT = '#,##0.00'


def _header_cell(ws, row: int, col: int, value: str, bg: str, font_size: int = 11,
                 bold: bool = True, font_color: str = "FFFFFF"):
    cell = ws.cell(row=row, column=col, value=value)
    cell.font      = Font(bold=bold, size=font_size, color=font_color,
                          name="Calibri")
    cell.fill      = PatternFill("solid", fgColor=bg)
    cell.alignment = Alignment(horizontal="center", vertical="center", wrap_text=True)
    cell.border    = THIN_BORDER
    return cell


def _data_cell(ws, row: int, col: int, value, bg: str = C_WHITE,
               bold: bool = False, number_format: str = None):
    cell = ws.cell(row=row, column=col, value=value)
    cell.font      = Font(bold=bold, size=10, name="Calibri")
    cell.fill      = PatternFill("solid", fgColor=bg)
    cell.alignment = Alignment(horizontal="left", vertical="center")
    cell.border    = THIN_BORDER
    if number_format:
        cell.number_format = number_format
    return cell


def _write_df_to_sheet(ws, df: pd.DataFrame, start_row: int = 2,
                       status_col: str = "Status", flag_col: str = "Flag"):
    STATUS_COLORS = {
        "Fully Matched":     C_GREEN,
        "TDS Mismatch":      C_RED,
        "Missing in Books":  C_RED,
        "Missing in 26AS":   C_YELLOW,
    }
    FLAG_COLORS = {
        "HIGH":   C_ORANGE,
        "MEDIUM": C_YELLOW,
        "LOW":    C_LIGHT_GREY,
    }
    AMOUNT_COLS = {"26AS_Gross", "26AS_TDS", "Books_Gross", "Books_TDS",
                   "Gross_Diff", "TDS_Diff"}

    cols = list(df.columns)
    # Header row
    for ci, col in enumerate(cols, 1):
        _header_cell(ws, start_row, ci, col, C_HEADER_MID, font_size=10)
    # Data rows
    for ri, (_, row_data) in enumerate(df.iterrows(), start_row + 1):
        status = str(row_data.get(status_col, ""))
        flag   = str(row_data.get(flag_col, ""))
        row_bg = FLAG_COLORS.get(flag) or STATUS_COLORS.get(status, C_WHITE)
        for ci, col in enumerate(cols, 1):
            val = row_data[col]
            if pd.isna(val):
                val = ""
            fmt = INR_FORMAT if col in AMOUNT_COLS else None
            _data_cell(ws, ri, ci, val, bg=row_bg, number_format=fmt)
    # Auto-width
    for ci, col in enumerate(cols, 1):
        max_len = max(len(str(col)),
                      max((len(str(df.iloc[ri][col])) for ri in range(min(len(df), 50))),
                          default=0))
        ws.column_dimensions[get_column_letter(ci)].width = min(max_len + 4, 40)


def generate_tds_excel_report(
    results_df: pd.DataFrame,
    summary: Dict,
    output: Union[str, IO[bytes], None] = None,
) -> bytes:
    """
    Build the TDS/TCS reconciliation Excel workbook.

    output: file path (str) or file-like object, or None (returns bytes).
    """
    wb = Workbook()

    # ── Sheet 1: Summary ─────────────────────────────────────────────────────
    ws_sum = wb.active
    ws_sum.title = "Summary"
    ws_sum.sheet_view.showGridLines = False

    # Title banner
    ws_sum.merge_cells("A1:F1")
    _header_cell(ws_sum, 1, 1, "TDS / TCS Reconciliation Report", C_HEADER_DARK,
                 font_size=14)
    ws_sum.row_dimensions[1].height = 32

    ws_sum.merge_cells("A2:F2")
    ts = datetime.now().strftime("%d %b %Y %H:%M")
    _header_cell(ws_sum, 2, 1, f"Generated: {ts}", C_HEADER_MID,
                 font_size=10, bold=False)

    metrics = [
        ("Total 26AS Entries",    summary.get("total_26as_entries",  0)),
        ("Total Books Entries",   summary.get("total_books_entries", 0)),
        ("Fully Matched",         summary.get("fully_matched",       0)),
        ("TDS Mismatch",          summary.get("tds_mismatch",        0)),
        ("Missing in Books",      summary.get("missing_in_books",    0)),
        ("Missing in 26AS",       summary.get("missing_in_26as",     0)),
        ("High Priority Flags",   summary.get("high_priority_flags", 0)),
        ("Total 26AS TDS (Rs.)",  summary.get("total_26as_tds",      0.0)),
        ("Total Books TDS (Rs.)", summary.get("total_books_tds",     0.0)),
        ("Net TDS Difference",    summary.get("net_tds_diff",        0.0)),
        ("Match Rate",            f"{summary.get('match_rate', 0):.1f}%"),
    ]

    for i, (label, value) in enumerate(metrics, 4):
        ws_sum.cell(row=i, column=1, value=label).font = Font(bold=True, name="Calibri")
        cell = ws_sum.cell(row=i, column=2, value=value)
        cell.font = Font(name="Calibri")
        if isinstance(value, float):
            cell.number_format = INR_FORMAT
        bg = C_GREEN if label == "Fully Matched" else (
             C_RED if "Missing" in label or "Mismatch" in label or
                     (label == "Net TDS Difference" and
                      abs(float(str(value).replace("%", "") or 0)) > 1) else C_WHITE)
        cell.fill = PatternFill("solid", fgColor=bg)

    ws_sum.column_dimensions["A"].width = 28
    ws_sum.column_dimensions["B"].width = 20

    # ── Helper to create data sheets ─────────────────────────────────────────
    def _add_sheet(title: str, df: pd.DataFrame, desc: str = ""):
        ws = wb.create_sheet(title=title)
        ws.sheet_view.showGridLines = False
        ws.merge_cells(f"A1:{get_column_letter(max(len(df.columns), 1))}1")
        _header_cell(ws, 1, 1, desc or title, C_HEADER_DARK, font_size=12)
        ws.row_dimensions[1].height = 24
        if not df.empty:
            _write_df_to_sheet(ws, df)
        return ws

    # Drop internal normalisation columns before export
    export_df = results_df.drop(columns=[c for c in results_df.columns
                                          if c.startswith("_")], errors="ignore")

    _add_sheet("All Results",        export_df,
               f"All TDS/TCS Reconciliation Results — {len(export_df)} rows")
    _add_sheet("High Priority",
               export_df[export_df.get("Flag", pd.Series()) == "HIGH"] if "Flag" in export_df.columns else pd.DataFrame(),
               "High Priority Flags — Immediate Action Required")
    _add_sheet("Missing in Books",
               export_df[export_df.get("Status", pd.Series()) == "Missing in Books"] if "Status" in export_df.columns else pd.DataFrame(),
               "26AS Entries Not Found in Books")
    _add_sheet("Missing in 26AS",
               export_df[export_df.get("Status", pd.Series()) == "Missing in 26AS"] if "Status" in export_df.columns else pd.DataFrame(),
               "Books Entries Not Reflected in Form 26AS")
    _add_sheet("TDS Mismatches",
               export_df[export_df.get("Status", pd.Series()) == "TDS Mismatch"] if "Status" in export_df.columns else pd.DataFrame(),
               "Matched Entries with TDS Amount Differences")

    # Save
    if output is None:
        buf = io.BytesIO()
        wb.save(buf)
        return buf.getvalue()
    else:
        wb.save(output)
        if hasattr(output, "seek"):
            output.seek(0)
        return b""
