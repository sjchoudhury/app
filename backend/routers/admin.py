"""routers/admin.py — Admin, dashboard, history, recurring issues."""
from fastapi import APIRouter, Request, HTTPException
from fastapi.responses import StreamingResponse
import io, json, logging

from recon_db import (
    get_error_log, get_bank_runs, get_bank_run_summary,
    get_payment_runs, get_payment_run_data,
    get_dashboard_summary, get_trend_data,
    get_recurring_bank_issues, get_recurring_payment_issues,
    get_audit_trail, get_bank_opening_balance,
)
from bank_report_generator import generate_bank_excel_report
from pr_report import generate_report
from ._deps import require_user, require_admin

logger = logging.getLogger(__name__)
router = APIRouter(tags=["admin"])


@router.get("/api/admin/error-log")
async def api_error_log(request: Request):
    user = require_user(request)
    if user["role"] != "super_admin":
        raise HTTPException(status_code=403, detail="Super admin only")
    return {"errors": get_error_log(limit=100)}


@router.get("/api/dashboard")
async def api_dashboard(request: Request):
    user    = require_user(request)
    company = None if user.get("role") == "super_admin" else user.get("company_name")
    return get_dashboard_summary(company=company)


@router.get("/api/trend/bank")
async def api_bank_trend(request: Request, months: int = 6):
    user    = require_user(request)
    company = user.get("company_name", "")
    return {"trend": get_trend_data(company, "bank", months)}


@router.get("/api/trend/payment")
async def api_payment_trend(request: Request, months: int = 6):
    user    = require_user(request)
    company = user.get("company_name", "")
    return {"trend": get_trend_data(company, "payment", months)}


@router.get("/api/bank/opening-balance")
async def api_bank_opening_balance(request: Request, company: str = "", period_from: str = ""):
    require_user(request)
    balance = get_bank_opening_balance(company, period_from)
    return {"opening_balance": balance}


# ── History ───────────────────────────────────────────────────────────────────

@router.get("/api/history/bank")
async def api_bank_history(request: Request):
    user = require_user(request)
    return {"runs": get_bank_runs(requesting_user=user)}


@router.get("/api/history/bank/{run_id}/download")
async def api_bank_redownload(run_id: str, request: Request):
    user    = require_user(request)
    summary = get_bank_run_summary(run_id)
    if not summary:
        raise HTTPException(status_code=404, detail="Run not found")
    import pandas as pd
    results_data = summary.get("results", [])
    if not results_data and summary.get("summary_json"):
        try:
            full = json.loads(summary["summary_json"])
            results_data = full.get("results", [])
        except Exception:
            pass
    results_df = pd.DataFrame(results_data) if results_data else pd.DataFrame()
    buf = io.BytesIO()
    generate_bank_excel_report(results_df, summary, buf)
    buf.seek(0)
    fname = f"BankRecon_{summary.get('company','').replace(' ','_')}_{summary.get('period','').replace(' ','_')}.xlsx"
    return StreamingResponse(buf, media_type="application/vnd.openxmlformats-officedocument.spreadsheetml.sheet",
                             headers={"Content-Disposition": f'attachment; filename="{fname}"'})


@router.get("/api/history/gst")
async def api_gst_history(request: Request):
    from logger_service import get_all_gstins, get_run_log
    user = require_user(request)
    gstins = get_all_gstins()
    history = []
    for gstin in gstins[:20]:
        runs = get_run_log(gstin)
        for run in (runs or [])[:5]:
            history.append({**run, "gstin": gstin})
    history.sort(key=lambda x: x.get("run_date", ""), reverse=True)
    return {"runs": history[:50]}


@router.get("/api/history/payment")
async def api_payment_history(request: Request):
    user = require_user(request)
    return {"runs": get_payment_runs(requesting_user=user)}


@router.get("/api/history/payment/{run_id}/download")
async def api_payment_redownload(run_id: str, request: Request):
    user = require_user(request)
    data = get_payment_run_data(run_id)
    if not data:
        raise HTTPException(status_code=404, detail="Run not found")
    buf = io.BytesIO()
    generate_report(data, buf)
    buf.seek(0)
    fname = f"PaymentRecon_{data.get('company','').replace(' ','_')}_{data.get('period','').replace(' ','_')}.xlsx"
    return StreamingResponse(buf, media_type="application/vnd.openxmlformats-officedocument.spreadsheetml.sheet",
                             headers={"Content-Disposition": f'attachment; filename="{fname}"'})


# ── Recurring issues + audit trail ───────────────────────────────────────────

@router.get("/api/recurring-issues")
async def api_recurring_issues(request: Request):
    user       = require_user(request)
    company_id = user.get("company_id")
    if not company_id:
        return {"bank": [], "payment": []}
    return {
        "bank":    get_recurring_bank_issues(company_id),
        "payment": get_recurring_payment_issues(company_id),
    }


@router.get("/api/audit-trail")
async def api_audit_trail_endpoint(request: Request,
                                    company: str = None, module: str = None,
                                    run_id: str = None, limit: int = 100):
    user = require_user(request)
    if user.get("role") not in ("admin", "super_admin"):
        raise HTTPException(status_code=403, detail="Admin access required")
    records = get_audit_trail(company=company, module=module, run_id=run_id, limit=limit)
    return {"records": records, "count": len(records)}
