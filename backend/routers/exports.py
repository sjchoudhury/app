"""
routers/exports.py — Tally XML and Zoho Books CSV export endpoints.

GET /api/export/bank/{run_id}/tally   → Tally Prime XML (VOUCHER format)
GET /api/export/bank/{run_id}/zoho    → Zoho Books CSV (Manual Journal import)
GET /api/export/bank/{run_id}/tally-csv → Tally-compatible CSV (simpler alternative)
"""
from __future__ import annotations
import io, json, logging, csv
from datetime import datetime
from typing import List, Dict, Any
from xml.etree.ElementTree import Element, SubElement, tostring
import xml.dom.minidom

from fastapi import APIRouter, Request, HTTPException
from fastapi.responses import StreamingResponse

from recon_db import get_bank_run_summary
from ._deps import require_user

logger = logging.getLogger(__name__)
router = APIRouter(prefix="/api/export", tags=["exports"])


# ── Helpers ───────────────────────────────────────────────────────────────────

def _parse_run(run_id: str) -> tuple[dict, list[dict]]:
    """Fetch run summary + results list. Raises 404 if not found."""
    summary = get_bank_run_summary(run_id)
    if not summary:
        raise HTTPException(status_code=404, detail=f"Run '{run_id}' not found")
    results: list[dict] = summary.get("results", [])
    if not results and summary.get("summary_json"):
        try:
            full    = json.loads(summary["summary_json"])
            results = full.get("results", [])
        except Exception:
            pass
    return summary, results


def _fmt_tally_date(date_str: str) -> str:
    """Convert various date strings to Tally's YYYYMMDD format."""
    if not date_str:
        return datetime.today().strftime("%Y%m%d")
    for fmt in ("%Y-%m-%d", "%d/%m/%Y", "%d-%m-%Y", "%d %b %Y", "%Y%m%d"):
        try:
            return datetime.strptime(str(date_str)[:10], fmt).strftime("%Y%m%d")
        except ValueError:
            continue
    return datetime.today().strftime("%Y%m%d")


def _rupee(val) -> str:
    try:
        return f"{float(val):.2f}"
    except (TypeError, ValueError):
        return "0.00"


# ── Tally XML ─────────────────────────────────────────────────────────────────

def _build_tally_xml(summary: dict, results: list[dict]) -> str:
    """
    Generate Tally Prime VOUCHER XML for unmatched and needs-review bank entries.

    Each unmatched bank debit  → Dr Bank A/c  / Cr Suspense A/c
    Each unmatched bank credit → Dr Suspense A/c / Cr Bank A/c
    Accountant is expected to reclassify from Suspense to correct ledger.
    """
    company    = summary.get("company", "Unknown")
    bank_ledger = f"Bank Account - {company}"

    envelope = Element("ENVELOPE")
    header   = SubElement(envelope, "HEADER")
    SubElement(header, "TALLYREQUEST").text = "Import Data"

    body    = SubElement(envelope, "BODY")
    imp_data = SubElement(body, "IMPORTDATA")
    req_desc = SubElement(imp_data, "REQUESTDESC")
    SubElement(req_desc, "REPORTNAME").text = "Vouchers"
    SubElement(req_desc, "STATICVARIABLES")
    req_data = SubElement(imp_data, "REQUESTDATA")

    voucher_count = 0
    for row in results:
        status = str(row.get("Status", ""))
        if status not in ("Unmatched in Bank", "Matched (Review)"):
            continue

        amount    = float(row.get("Bank_Amount", 0) or 0)
        direction = str(row.get("Direction", "")).lower()
        date_str  = str(row.get("Bank_Date", "") or row.get("date", ""))
        desc      = str(row.get("Bank_Description", "") or row.get("description", ""))
        ref_no    = str(row.get("Bank_Ref", "") or "")

        tally_msg = SubElement(req_data, "TALLYMESSAGE")
        tally_msg.set("xmlns:UDF", "TallyUDF")
        voucher = SubElement(tally_msg, "VOUCHER")
        voucher.set("VCHTYPE", "Journal")
        voucher.set("ACTION", "Create")

        SubElement(voucher, "DATE").text             = _fmt_tally_date(date_str)
        SubElement(voucher, "NARRATION").text        = f"{desc} | Ref: {ref_no} | FinRecon Run: {summary.get('run_id','')}"
        SubElement(voucher, "VOUCHERTYPENAME").text  = "Journal"
        SubElement(voucher, "VOUCHERNUMBER").text    = ref_no or f"FR-{voucher_count+1:04d}"
        SubElement(voucher, "EFFECTIVEDATE").text    = _fmt_tally_date(date_str)

        # Determine Dr/Cr based on direction
        is_debit = direction in ("debit", "dr", "withdrawal", "out")

        # Leg 1: Bank
        leg1 = SubElement(voucher, "ALLLEDGERENTRIES.LIST")
        SubElement(leg1, "LEDGERNAME").text  = bank_ledger
        SubElement(leg1, "ISDEEMEDPOSITIVE").text = "Yes" if is_debit else "No"
        SubElement(leg1, "AMOUNT").text      = f"-{_rupee(amount)}" if is_debit else _rupee(amount)

        # Leg 2: Suspense
        leg2 = SubElement(voucher, "ALLLEDGERENTRIES.LIST")
        SubElement(leg2, "LEDGERNAME").text  = "Suspense Account"
        SubElement(leg2, "ISDEEMEDPOSITIVE").text = "No" if is_debit else "Yes"
        SubElement(leg2, "AMOUNT").text      = _rupee(amount) if is_debit else f"-{_rupee(amount)}"

        voucher_count += 1

    # Pretty-print
    raw  = tostring(envelope, encoding="unicode")
    dom  = xml.dom.minidom.parseString(raw)
    pretty = dom.toprettyxml(indent="  ", encoding="utf-8").decode("utf-8")
    return pretty


# ── Zoho Books CSV ─────────────────────────────────────────────────────────────

_ZOHO_HEADERS = [
    "Date", "Journal#", "Reference#", "Notes",
    "Account", "Debit", "Credit", "Description",
]


def _build_zoho_csv(summary: dict, results: list[dict]) -> str:
    buf = io.StringIO()
    writer = csv.DictWriter(buf, fieldnames=_ZOHO_HEADERS, lineterminator="\r\n")
    writer.writeheader()

    company = summary.get("company", "Unknown")
    run_id  = summary.get("run_id", "")
    row_num = 0

    for row in results:
        status = str(row.get("Status", ""))
        if status not in ("Unmatched in Bank", "Matched (Review)"):
            continue

        amount    = float(row.get("Bank_Amount", 0) or 0)
        direction = str(row.get("Direction", "")).lower()
        date_raw  = str(row.get("Bank_Date", "") or "")
        desc      = str(row.get("Bank_Description", "") or "")
        ref_no    = str(row.get("Bank_Ref", "") or "")

        # Zoho expects DD MMM YYYY
        try:
            for fmt in ("%Y-%m-%d", "%d/%m/%Y", "%d-%m-%Y"):
                try:
                    date_fmt = datetime.strptime(date_raw[:10], fmt).strftime("%d %b %Y")
                    break
                except ValueError:
                    date_fmt = date_raw
        except Exception:
            date_fmt = date_raw

        journal_no = f"FR-{run_id}-{row_num+1:04d}"
        is_debit   = direction in ("debit", "dr", "withdrawal", "out")

        writer.writerow({
            "Date":       date_fmt,
            "Journal#":   journal_no,
            "Reference#": ref_no,
            "Notes":      f"FinRecon import | Status: {status}",
            "Account":    f"Bank - {company}",
            "Debit":      f"{amount:.2f}" if is_debit else "",
            "Credit":     "" if is_debit else f"{amount:.2f}",
            "Description": desc,
        })
        writer.writerow({
            "Date":       "",
            "Journal#":   "",
            "Reference#": "",
            "Notes":      "",
            "Account":    "Suspense Account",
            "Debit":      "" if is_debit else f"{amount:.2f}",
            "Credit":     f"{amount:.2f}" if is_debit else "",
            "Description": f"Awaiting reclassification | {desc}",
        })
        row_num += 1

    return buf.getvalue()


# ── Tally CSV (simpler alternative) ──────────────────────────────────────────

_TALLY_CSV_HEADERS = [
    "Date", "Voucher Type", "Voucher Number", "Narration",
    "Ledger Name", "Dr/Cr", "Amount",
]


def _build_tally_csv(summary: dict, results: list[dict]) -> str:
    buf    = io.StringIO()
    writer = csv.DictWriter(buf, fieldnames=_TALLY_CSV_HEADERS, lineterminator="\r\n")
    writer.writeheader()

    company = summary.get("company", "Unknown")
    run_id  = summary.get("run_id", "")
    row_num = 0

    for row in results:
        status = str(row.get("Status", ""))
        if status not in ("Unmatched in Bank", "Matched (Review)"):
            continue

        amount    = float(row.get("Bank_Amount", 0) or 0)
        direction = str(row.get("Direction", "")).lower()
        date_raw  = str(row.get("Bank_Date", "") or "")
        desc      = str(row.get("Bank_Description", "") or "")
        ref_no    = str(row.get("Bank_Ref", "") or "")
        is_debit  = direction in ("debit", "dr", "withdrawal", "out")

        tally_date = _fmt_tally_date(date_raw)
        vch_no     = ref_no or f"FR-{row_num+1:04d}"

        writer.writerow({"Date": tally_date, "Voucher Type": "Journal",
                         "Voucher Number": vch_no, "Narration": desc,
                         "Ledger Name": f"Bank - {company}",
                         "Dr/Cr": "Dr" if is_debit else "Cr",
                         "Amount": f"{amount:.2f}"})
        writer.writerow({"Date": tally_date, "Voucher Type": "Journal",
                         "Voucher Number": vch_no, "Narration": desc,
                         "Ledger Name": "Suspense Account",
                         "Dr/Cr": "Cr" if is_debit else "Dr",
                         "Amount": f"{amount:.2f}"})
        row_num += 1

    return buf.getvalue()


# ── Routes ────────────────────────────────────────────────────────────────────

@router.get("/bank/{run_id}/tally")
async def export_bank_tally_xml(run_id: str, request: Request):
    """Export unmatched bank transactions as Tally Prime VOUCHER XML."""
    require_user(request)
    summary, results = _parse_run(run_id)
    xml_content = _build_tally_xml(summary, results)
    company = summary.get("company", "").replace(" ", "_")
    period  = summary.get("period", "").replace(" ", "_")
    fname   = f"TallyImport_{company}_{period}_{run_id}.xml"
    return StreamingResponse(
        io.BytesIO(xml_content.encode("utf-8")),
        media_type="application/xml",
        headers={"Content-Disposition": f'attachment; filename="{fname}"'},
    )


@router.get("/bank/{run_id}/tally-csv")
async def export_bank_tally_csv(run_id: str, request: Request):
    """Export unmatched bank transactions as Tally-compatible CSV."""
    require_user(request)
    summary, results = _parse_run(run_id)
    csv_content = _build_tally_csv(summary, results)
    company = summary.get("company", "").replace(" ", "_")
    period  = summary.get("period", "").replace(" ", "_")
    fname   = f"TallyImport_{company}_{period}_{run_id}.csv"
    return StreamingResponse(
        io.BytesIO(csv_content.encode("utf-8-sig")),  # BOM for Excel
        media_type="text/csv",
        headers={"Content-Disposition": f'attachment; filename="{fname}"'},
    )


@router.get("/bank/{run_id}/zoho")
async def export_bank_zoho_csv(run_id: str, request: Request):
    """Export unmatched bank transactions as Zoho Books Manual Journal CSV."""
    require_user(request)
    summary, results = _parse_run(run_id)
    csv_content = _build_zoho_csv(summary, results)
    company = summary.get("company", "").replace(" ", "_")
    period  = summary.get("period", "").replace(" ", "_")
    fname   = f"ZohoImport_{company}_{period}_{run_id}.csv"
    return StreamingResponse(
        io.BytesIO(csv_content.encode("utf-8-sig")),
        media_type="text/csv",
        headers={"Content-Disposition": f'attachment; filename="{fname}"'},
    )
