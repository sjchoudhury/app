"""
Standalone server for distribution - no database required.
"""
from fastapi import FastAPI, UploadFile, File, Form, Response, HTTPException, Request
from fastapi.responses import StreamingResponse, HTMLResponse, JSONResponse
from fastapi.staticfiles import StaticFiles
from starlette.middleware.cors import CORSMiddleware
import os
import logging
import io
import threading
import time
import uvicorn
import pandas as pd
from pathlib import Path
from datetime import datetime
from logger_service import save_run_log, save_vendor_history, get_run_log, get_vendor_history, get_vendor_trends, get_all_gstins
from typing import Optional, List, Dict, Any

from books_loader import load_books_from_bytes
from ims_loader import load_ims_from_bytes, extract_ims_metadata
from reconciliation_logic import reconcile_data
from report_generator import generate_excel_report, generate_csv_report
from bank_statement_loader import load_bank_statement_from_bytes
from erp_ledger_loader import load_erp_ledger_from_bytes
from bank_reconciliation_logic import reconcile_bank
from bank_report_generator import generate_bank_excel_report
from pr_loader import load_all_files, detect_file_type
from uncategorized_loader import load_uncategorized_from_bytes
from ai_classifier import classify_unmatched_transactions, generate_cfr_narrative, \
    explain_differences, generate_journal_entries
from pr_logic import run_reconciliation
from email_service import (
    send_welcome_email, send_account_created_email, send_contact_notification,
    send_forgot_password_email, send_temp_password_email,
    send_registration_alert, send_approval_email,
    send_rejection_email, send_error_alert,
)
from recon_db import (
    verify_session, login as db_login, logout as db_logout,
    register as db_register,
    create_user, list_users, change_password,
    toggle_user_active, get_all_companies,
    forgot_password, admin_reset_password,
    save_bank_run, get_bank_runs, get_bank_run_summary, get_bank_opening_balance,
    save_payment_run, get_payment_runs, get_payment_run_data,
    get_dashboard_summary, get_trend_data,
    change_email, update_profile_name,
    get_pending_users, approve_user, reject_user,
    delete_user, restore_user, log_error, get_error_log,
    # ── Client management (Phase 1 multi-tenant) ──────────────────────────
    create_client, list_clients, get_client, update_client,
    toggle_client_active, get_client_runs, get_client_summary,
    # ── Recurring issue detection (Phase 3) ───────────────────────────────
    get_recurring_bank_issues, get_recurring_payment_issues,
    log_audit_event, get_audit_trail,
)
from pr_report import generate_report
from file_validator import validate_file, validate_bank_pair
from license_manager import get_current_plan, activate_key, get_hardware_fingerprint
from tds_loader import load_26as_from_bytes, load_tds_books_from_bytes
from tds_logic import reconcile_tds
from tds_report import generate_tds_excel_report

def _safe_filename(s: str) -> str:
    """Replace non-ASCII and problematic chars for HTTP Content-Disposition."""
    return (s.replace('\u2013', '-')   # en-dash
             .replace('\u2014', '-')   # em-dash
             .replace('\u2019', "'")   # smart quote
             .replace('\u20b9', 'Rs')  # rupee sign
             .encode('ascii', 'ignore').decode('ascii')
             .replace(' ', '_'))


logging.basicConfig(level=logging.INFO)
logger = logging.getLogger(__name__)

app = FastAPI(title="GST IMS Reconciliation Tool")

# Log active license plan on every startup
try:
    _plan = get_current_plan()
    logger.info(f"License plan: {_plan['label']} (sku={_plan['sku']} expiry={_plan.get('expiry')})")
except Exception as _lic_err:
    logger.warning(f"License check failed: {_lic_err}")

def _get_user(request: Request) -> Optional[Dict]:
    token = request.cookies.get("recon_token") or \
            request.headers.get("Authorization", "").replace("Bearer ", "").strip()
    return verify_session(token) if token else None

def _require_user(request: Request) -> Dict:
    user = _get_user(request)
    if not user:
        raise HTTPException(status_code=401, detail="Login required")
    return user

app.add_middleware(
    CORSMiddleware,
    allow_origins=["*"],
    allow_methods=["*"],
    allow_headers=["*"],
)

# Serve frontend HTML - handle both PyInstaller bundle and normal run
import sys
if getattr(sys, 'frozen', False):
    BASE_DIR = Path(sys._MEIPASS)
else:
    BASE_DIR = Path(__file__).parent.parent
FRONTEND_DIR = BASE_DIR / 'frontend'

# ── Static files (sidebar.js, etc.) ──────────────────────────────────────────
STATIC_DIR = FRONTEND_DIR / 'static'
STATIC_DIR.mkdir(exist_ok=True)
try:
    from fastapi.staticfiles import StaticFiles as _SF
    app.mount("/static", _SF(directory=str(STATIC_DIR)), name="static")
except Exception as _sm:
    logger.warning(f"Static mount skipped: {_sm}")

def _serve_html(filename: str):
    path = FRONTEND_DIR / filename
    if path.exists():
        return HTMLResponse(content=path.read_text(encoding='utf-8'))
    return HTMLResponse(content=f"<h1>{filename} not found</h1>", status_code=404)

@app.get("/", response_class=HTMLResponse)
async def serve_home(request: Request):
    user = _get_user(request)
    if user:
        from fastapi.responses import RedirectResponse
        return RedirectResponse(url='/dashboard')
    return _serve_html('login.html')

@app.get("/login", response_class=HTMLResponse)
async def serve_login():
    return _serve_html('login.html')

@app.get("/dashboard", response_class=HTMLResponse)
async def serve_dashboard():
    return _serve_html('dashboard.html')

@app.get("/gst", response_class=HTMLResponse)
async def serve_gst():
    return _serve_html('gst.html')

@app.get("/bank", response_class=HTMLResponse)
async def serve_bank():
    return _serve_html('bank.html')

# Legacy — keep /app working for anyone who bookmarked it
@app.get("/app", response_class=HTMLResponse)
async def serve_app():
    return _serve_html('gst.html')


def _safe_val(val):
    """Convert any value to a JSON-safe Python native type."""
    import numpy as np
    if val is None: return None
    if isinstance(val, float) and (val != val): return None  # NaN
    if isinstance(val, (np.integer,)): return int(val)
    if isinstance(val, (np.floating,)): return float(val)
    if isinstance(val, (np.bool_,)): return bool(val)
    if hasattr(val, 'isoformat'): return str(val)
    if isinstance(val, (np.ndarray,)): return val.tolist()
    return val

def df_to_json_safe(results_df: pd.DataFrame) -> List[Dict]:
    results_list = []
    for _, row in results_df.iterrows():
        record = {col: _safe_val(row[col]) for col in results_df.columns}
        results_list.append(record)
    return results_list

def summary_to_json_safe(summary: dict) -> dict:
    """Recursively convert summary dict to JSON-safe types, stripping DataFrames."""
    if not summary: return {}
    import numpy as np
    import pandas as pd
    out = {}
    for k, v in summary.items():
        if isinstance(v, pd.DataFrame): continue  # skip DataFrames
        if isinstance(v, dict): out[k] = summary_to_json_safe(v)
        else: out[k] = _safe_val(v)
    return out



def apply_date_filter(df, date_from: str, date_to: str):
    """Filter dataframe by date range if provided. Works for any df with a 'date' column."""
    if not date_from or not date_to:
        return df
    date_col = next((c for c in df.columns if c.lower() == 'date'), None)
    if not date_col:
        return df
    try:
        import pandas as pd
        dates = pd.to_datetime(df[date_col], errors='coerce')
        from_dt = pd.to_datetime(date_from, dayfirst=True)
        to_dt   = pd.to_datetime(date_to,   dayfirst=True)
        mask = (dates >= from_dt) & (dates <= to_dt)
        filtered = df[mask].copy()
        logger.info(f"Date filter {date_from}–{date_to}: {len(df)} → {len(filtered)} rows")
        return filtered
    except Exception as e:
        logger.warning(f"Date filter failed: {e}")
        return df


def _get_period_bounds(meta_dict: dict, bank_df, erp_df):
    """
    Resolve the FY period start and end dates from available metadata.
    Priority: bank header → ERP header → ERP data date range.
    Returns (period_from_str_dd/mm/yyyy, period_to_str_dd/mm/yyyy) or ('', '').
    """
    p_from = meta_dict.get('period_from', '')
    p_to   = meta_dict.get('period_to',   '')
    if p_from and p_to:
        return p_from, p_to
    # Fallback: derive from ERP data
    if erp_df is not None and not erp_df.empty and 'date' in erp_df.columns:
        import pandas as _pd
        dates = _pd.to_datetime(erp_df['date'], errors='coerce').dropna()
        if not dates.empty:
            return (dates.min().strftime('%d/%m/%Y'),
                    dates.max().strftime('%d/%m/%Y'))
    return '', ''

@app.post("/api/reconcile")
async def reconcile_files(
    request: Request,
    books_file: UploadFile = File(...),
    ims_file: UploadFile = File(...),
    date_from: str = Form(None),
    date_to: str = Form(None)
):
    messages = []
    try:
        books_bytes = await books_file.read()
        ims_bytes = await ims_file.read()

        # ── Validate files before parsing ─────────────────────────────────
        ok, _, err = validate_file(books_bytes, books_file.filename or '', 'gst_books')
        if not ok:
            raise HTTPException(status_code=422, detail=f"Purchase Register: {err}")
        ok, _, err = validate_file(ims_bytes, ims_file.filename or '', 'gst_ims')
        if not ok:
            raise HTTPException(status_code=422, detail=f"IMS / GSTR-2B: {err}")

        books_df, books_messages = load_books_from_bytes(books_bytes, books_file.filename or "books.xlsx")
        books_df = apply_date_filter(books_df, date_from, date_to)
        messages.extend(books_messages)

        ims_df, ims_messages, ims_meta_raw = load_ims_from_bytes(ims_bytes, ims_file.filename or "ims.xlsx")
        gstin = ims_meta_raw.get("gstin", "") if isinstance(ims_meta_raw, dict) else str(ims_meta_raw or "")
        messages.extend(ims_messages)
        
        ims_metadata = ims_meta_raw if isinstance(ims_meta_raw, dict) else extract_ims_metadata(ims_df, ims_file.filename or "")

        results_df, summary = reconcile_data(
            books_df,
            ims_df,
            ims_metadata
        )

        # ── Save logs ──
        try:
            run_gstin = gstin or ims_metadata.get('gstin', 'UNKNOWN')
            run_entry = save_run_log(
                gstin=run_gstin, summary=summary,
                books_filename=books_file.filename or '',
                ims_filename=ims_file.filename or '',
                date_from=date_from, date_to=date_to
            )
            vdf = summary.get('vendor_summary')
            if vdf is not None and not vdf.empty:
                save_vendor_history(run_gstin, vdf, summary.get('return_period','—'), run_entry['run_id'])
        except Exception as log_err:
            logger.warning(f"Log save failed (non-critical): {log_err}")

        return {
            "results": df_to_json_safe(results_df),
            "summary": summary_to_json_safe(summary),
            "messages": messages,
            "books_filename": books_file.filename,
            "ims_filename": ims_file.filename,
            "gstin": gstin or ""
        }
    except Exception as e:
        logger.error(f"Reconciliation error: {str(e)}")
        try: _fire_error_alert("GST Reconciliation", e, _get_user(request))
        except Exception: pass
        raise HTTPException(status_code=500, detail=str(e))

@app.post("/api/reconcile/download-excel")
async def download_excel(
    books_file: UploadFile = File(...),
    ims_file: UploadFile = File(...),
    date_from: str = Form(None),
    date_to: str = Form(None)
):
    try:
        books_bytes = await books_file.read()
        ims_bytes = await ims_file.read()

        books_df, _ = load_books_from_bytes(books_bytes, books_file.filename or "books.xlsx")
        books_df = apply_date_filter(books_df, date_from, date_to)
        ims_df, _, ims_metadata = load_ims_from_bytes(ims_bytes, ims_file.filename or "ims.xlsx")

        results_df, summary = reconcile_data(
            books_df,
            ims_df,
            ims_metadata
        )


        excel_bytes = generate_excel_report(results_df, summary)
        timestamp = datetime.now().strftime('%Y%m%d_%H%M%S')
        # Build descriptive filename: GST_Recon_COMPANY_GSTIN_PERIOD_TIMESTAMP.xlsx
        _co  = _safe_filename(summary.get("company", "") or "")[:20]
        _gst = (summary.get("gstin", "") or "")[:15]
        _per = _safe_filename(summary.get("return_period", "") or "")[:10]
        _parts = ["GST_Recon"] + [p for p in [_co, _gst, _per] if p] + [timestamp]
        _fname_xl = "_".join(_parts) + ".xlsx"

        return StreamingResponse(
            io.BytesIO(excel_bytes),
            media_type="application/vnd.openxmlformats-officedocument.spreadsheetml.sheet",
            headers={"Content-Disposition": f"attachment; filename={_fname_xl}"}
        )
    except Exception as e:
        logger.error(f"Excel error: {str(e)}")
        raise HTTPException(status_code=500, detail=str(e))


@app.post("/api/reconcile/download-csv")
async def download_csv(
    books_file: UploadFile = File(...),
    ims_file: UploadFile = File(...),
    date_from: str = Form(None),
    date_to: str = Form(None)
):
    try:
        books_bytes = await books_file.read()
        ims_bytes = await ims_file.read()

        books_df, _ = load_books_from_bytes(books_bytes, books_file.filename or "books.xlsx")
        books_df = apply_date_filter(books_df, date_from, date_to)
        ims_df, _, ims_metadata = load_ims_from_bytes(ims_bytes, ims_file.filename or "ims.xlsx")
        results_df, _ = reconcile_data(books_df, ims_df, ims_metadata)

        csv_content = generate_csv_report(results_df)
        timestamp = datetime.now().strftime('%Y%m%d_%H%M%S')

        return Response(
            content=csv_content,
            media_type="text/csv",
            headers={"Content-Disposition": f"attachment; filename=GST_Recon_{timestamp}.csv"}
        )
    except Exception as e:
        raise HTTPException(status_code=500, detail=str(e))


@app.get("/api/health")
@app.get("/health")
async def health():
    return {"status": "healthy"}


# ── License API ───────────────────────────────────────────────────────────────

@app.get("/api/license/status")
async def api_license_status(request: Request):
    """Return current license plan."""
    try:
        plan = get_current_plan()
        return {
            "sku":           plan["sku"],
            "label":         plan["label"],
            "expiry":        plan.get("expiry"),
            "max_companies": plan["max_companies"],
            "ca_firm_mode":  plan["ca_firm_mode"],
            "multi_user":    plan["multi_user"],
            "hardware_fp":   get_hardware_fingerprint()[:12] + "...",
        }
    except Exception as exc:
        return JSONResponse({"error": str(exc)}, status_code=500)


@app.post("/api/license/activate")
async def api_license_activate(request: Request):
    """Activate a Pro license key. Admin only."""
    user = _require_user(request)
    if user.get("role") not in ("admin", "super_admin"):
        raise HTTPException(status_code=403, detail="Admin access required")
    body = await request.json()
    key = (body.get("key") or "").strip()
    if not key:
        return JSONResponse({"ok": False, "error": "key is required"}, status_code=400)
    result = activate_key(key)
    if result["ok"]:
        import license_manager as _lm
        _lm._cached_plan = None
    return result


@app.get("/api/audit-trail")
async def api_audit_trail_endpoint(request: Request,
                                    company: str = None, module: str = None,
                                    run_id: str = None, limit: int = 100):
    """Return immutable audit trail. Admin/super_admin only."""
    user = _require_user(request)
    if user.get("role") not in ("admin", "super_admin"):
        raise HTTPException(status_code=403, detail="Admin access required")
    records = get_audit_trail(company=company, module=module, run_id=run_id, limit=limit)
    return {"records": records, "count": len(records)}


def open_browser():
    time.sleep(2)
    # Browser auto-open disabled in SaaS mode
    pass


def _fire_error_alert(module: str, exc: Exception, user: dict = None):
    """Log error to DB and email super admin. Always non-fatal."""
    import traceback as _tb
    tb_str   = _tb.format_exc()
    err_type = type(exc).__name__
    err_msg  = str(exc)
    occurred = datetime.now().strftime("%d-%m-%Y %H:%M:%S")
    try:
        log_error(module, err_type, err_msg, tb_str, user)
    except Exception as _le:
        logger.warning(f"log_error failed: {_le}")
    try:
        send_error_alert(
            module=module, error_type=err_type, error_msg=err_msg,
            traceback_str=tb_str,
            user_email=user.get("email","")        if user else "",
            user_name =user.get("name","")         if user else "",
            company   =user.get("company_name","") if user else "",
            occurred_at=occurred,
        )
    except Exception as _ee:
        logger.warning(f"send_error_alert failed: {_ee}")




@app.get("/api/logs/gstins")
async def list_gstins():
    """List all GSTINs that have logs."""
    try:
        return {"gstins": get_all_gstins()}
    except Exception as e:
        raise HTTPException(status_code=500, detail=str(e))


@app.get("/api/logs/{gstin}/runs")
async def get_runs(gstin: str):
    """Get run history for a GSTIN."""
    try:
        return {"runs": get_run_log(gstin)}
    except Exception as e:
        raise HTTPException(status_code=500, detail=str(e))


@app.get("/api/logs/{gstin}/vendors")
async def get_vendors(gstin: str):
    """Get vendor trends for a GSTIN."""
    try:
        return {"vendors": get_vendor_trends(gstin)}
    except Exception as e:
        raise HTTPException(status_code=500, detail=str(e))


# ── Heartbeat watchdog ────────────────────────────────────────────────
import time
import signal

_last_heartbeat = time.time()
_HEARTBEAT_TIMEOUT = 15  # seconds — shutdown if no ping for this long

@app.post("/api/heartbeat")
async def heartbeat():
    global _last_heartbeat
    _last_heartbeat = time.time()
    return {"status": "alive"}

def _watchdog():
    """Background thread — shuts down server if browser tab is closed."""
    # Wait a bit on startup before watching
    time.sleep(20)
    while True:
        time.sleep(5)
        if time.time() - _last_heartbeat > _HEARTBEAT_TIMEOUT:
            logger.info("No heartbeat received — browser tab closed. Shutting down.")
            os.kill(os.getpid(), signal.SIGTERM)
            break



@app.get("/payment", response_class=HTMLResponse)
async def payment_page():
    return _serve_html("payment.html")

@app.get("/clients", response_class=HTMLResponse)
async def serve_clients():
    return _serve_html("clients.html")

@app.get("/runs", response_class=HTMLResponse)
async def serve_runs():
    return _serve_html("runs.html")


def _clean(obj):
    """Recursively convert numpy/pandas types to JSON-safe Python types."""
    import numpy as np, math
    if isinstance(obj, dict):   return {k: _clean(v) for k, v in obj.items()}
    if isinstance(obj, list):   return [_clean(i) for i in obj]
    if isinstance(obj, np.integer): return int(obj)
    if isinstance(obj, np.floating):
        v = float(obj)
        return None if (math.isnan(v) or math.isinf(v)) else v
    if isinstance(obj, np.bool_):   return bool(obj)
    if isinstance(obj, np.ndarray): return _clean(obj.tolist())
    if hasattr(obj, 'item'):        return obj.item()
    if hasattr(obj, 'isoformat'):   return obj.isoformat()
    return obj


@app.post("/api/payment-reconcile")
async def payment_reconcile(
    request:   Request,
    erp_files: List[UploadFile] = File(...),
    gw_files:  List[UploadFile] = File(default=[]),
):
    try:
        erp_pairs = [(f.filename, await f.read()) for f in erp_files]
        gw_pairs  = [(f.filename, await f.read()) for f in gw_files]

        # ── Validate ERP and gateway files ─────────────────────────────────
        for fname, fbytes in erp_pairs:
            ok, _, err = validate_file(fbytes, fname or '', 'payment_erp')
            if not ok:
                raise HTTPException(status_code=422, detail=f"ERP file '{fname}': {err}")
        for fname, fbytes in gw_pairs:
            ok, _, err = validate_file(fbytes, fname or '', 'payment_gw')
            if not ok:
                raise HTTPException(status_code=422, detail=f"Gateway file '{fname}': {err}")

        loaded = load_all_files(erp_pairs, gw_pairs)
        result = run_reconciliation(loaded)
        try:
            user = _get_user(request)
            save_payment_run(result,
                user_id=user['id'] if user else None,
                user_name=user['name'] if user else 'System',
                company_id=user.get('company_id') if user else None)
        except Exception as _log_err:
            logger.warning(f"Payment run log failed (non-fatal): {_log_err}")
        return JSONResponse(content=_clean(result))
    except Exception as e:
        logger.error(f"Payment recon error: {e}", exc_info=True)
        try: _fire_error_alert("Payment Reconciliation", e, _get_user(request))
        except Exception: pass
        raise HTTPException(status_code=500, detail=str(e))
@app.post("/api/payment-reconcile/download")
async def payment_reconcile_download(request: Request):
    try:
        data  = await request.json()
        excel = generate_report(data)
        co    = (data.get('company') or 'Report').replace(' ', '_')
        per   = (data.get('period')  or '').replace(' ', '_')
        fname = f"Payment_Recon_{co}_{per}.xlsx"
        return Response(
            content=excel,
            media_type="application/vnd.openxmlformats-officedocument.spreadsheetml.sheet",
            headers={"Content-Disposition": f"attachment; filename={fname}"},
        )
    except Exception as e:
        logger.error(f"Payment recon download error: {e}", exc_info=True)
        raise HTTPException(status_code=500, detail=str(e))


@app.post("/api/bank-reconcile")
async def bank_reconcile(
    request:    Request,
    bank_file:  UploadFile = File(...),
    erp_file:   UploadFile = File(...),
    uncat_file: Optional[UploadFile] = File(None),
    date_from:  Optional[str] = Form(None),
    date_to:    Optional[str] = Form(None),
):
    try:
        bank_bytes = await bank_file.read()
        erp_bytes  = await erp_file.read()

        # ── Validate files before parsing (also catches swapped uploads) ──
        pair_errors = validate_bank_pair(
            bank_bytes, bank_file.filename or '',
            erp_bytes,  erp_file.filename  or '',
        )
        if pair_errors:
            raise HTTPException(status_code=422, detail=' | '.join(pair_errors))

        bank_df, bank_messages = load_bank_statement_from_bytes(bank_bytes, bank_file.filename or "bank.pdf")
        erp_df, erp_messages, erp_meta = load_erp_ledger_from_bytes(erp_bytes, erp_file.filename or "erp.xlsx")

        # ── Immediate visibility into what was loaded ──────────────────────
        logger.info(f"[BANK-RECON] Bank rows loaded : {len(bank_df)}")
        logger.info(f"[BANK-RECON] ERP  rows loaded : {len(erp_df)}")
        if not bank_messages and bank_df.empty:
            logger.warning("[BANK-RECON] Bank file returned 0 rows — check loader logs above")
        if erp_df.empty:
            logger.warning(f"[BANK-RECON] ERP file returned 0 rows — messages: {erp_messages}")
            # Return a helpful JSON error so the UI shows a real message
            return JSONResponse(status_code=400, content={
                "detail": (
                    "Your ERP/ledger file could not be parsed — 0 transactions found. "
                    "Check that the file is a proper account ledger export (Zoho Books, "
                    "Tally, Busy, QuickBooks, Federal Bank CSV, etc.) with Date and "
                    "Debit/Credit columns. "
                    f"Parser messages: {'; '.join(erp_messages[-3:])}"
                ),
                "erp_messages": erp_messages,
                "bank_rows": len(bank_df),
                "erp_rows": 0,
            })

        # ── Optional uncategorized file ────────────────────────────────────
        uncat_df      = None
        uncat_summary  = {}
        uncat_messages = []
        if uncat_file and uncat_file.filename:
            uncat_bytes = await uncat_file.read()
            uncat_df_raw, uncat_messages, uncat_meta = load_uncategorized_from_bytes(
                uncat_bytes,
                uncat_file.filename or "uncat.xlsx",
                account_number='',
                bank_filename=bank_file.filename or '',
            )
            # uncat_df_raw is the filtered+normalised df — pass it to reconcile_bank
            uncat_df = uncat_df_raw if (uncat_df_raw is not None and not uncat_df_raw.empty) else None
            uncat_summary = {
                'uncat_matched': uncat_meta.get('matched_rows', 0),
                'uncat_total':   uncat_meta.get('total_rows', 0),
                'uncat_account': uncat_meta.get('bank_label', ''),
            }
        # Build meta_dict: bank statement is the most authoritative source for
        # period (it contains the exact statement period in its header).
        # ERP company name takes precedence for company, bank name as fallback.
        if isinstance(erp_meta, dict):
            meta_dict = erp_meta
        else:
            meta_dict = {'company': str(erp_meta)} if erp_meta else {}

        # PRIORITY 1: Bank statement header period (most authoritative)
        if '_bank_period' in bank_df.columns and bank_df['_bank_period'].iloc[0]:
            meta_dict['period']      = bank_df['_bank_period'].iloc[0]
            meta_dict['period_from'] = bank_df['_bank_period_from'].iloc[0] if '_bank_period_from' in bank_df.columns else meta_dict.get('period_from', '')
            meta_dict['period_to']   = bank_df['_bank_period_to'].iloc[0]   if '_bank_period_to'   in bank_df.columns else meta_dict.get('period_to', '')

        # PRIORITY 2: ERP company name (if ERP has one, prefer it)
        if not meta_dict.get('company') and '_bank_account_name' in bank_df.columns:
            meta_dict['company'] = bank_df['_bank_account_name'].iloc[0]

        # PRIORITY 3: Fallback — compute period from ERP data date range only if bank gave nothing
        if not meta_dict.get('period') and not erp_df.empty and 'date' in erp_df.columns:
            from datetime import datetime as _dt
            dates = erp_df['date'].dropna()
            if not dates.empty:
                d_from = _dt.strptime(str(dates.min())[:10], '%Y-%m-%d')
                d_to   = _dt.strptime(str(dates.max())[:10], '%Y-%m-%d')
                meta_dict['period_from'] = d_from.strftime('%d/%m/%Y')
                meta_dict['period_to']   = d_to.strftime('%d/%m/%Y')
                from bank_reconciliation_logic import _smart_period_label
                meta_dict['period'] = _smart_period_label(d_from, d_to)
        for key in ('company', 'period', 'period_from', 'period_to'):
            if meta_dict.get(key):
                erp_df[f'_{key}'] = meta_dict[key]

        # ── Date Filtering ───────────────────────────────────────────────────
        # If UI date pickers were used, honour them directly.
        # Otherwise auto-derive period from bank/ERP metadata.
        if date_from and date_to:
            bank_df  = apply_date_filter(bank_df,  date_from, date_to)
            erp_df   = apply_date_filter(erp_df,   date_from, date_to)
            if uncat_df is not None and not uncat_df.empty:
                uncat_df = apply_date_filter(uncat_df, date_from, date_to)
            logger.info(f"Manual date filter {date_from}–{date_to} applied")
        else:
            _p_from, _p_to = _get_period_bounds(meta_dict, bank_df, erp_df)
            if _p_from and _p_to:
                before_bank = len(bank_df)
                before_erp  = len(erp_df)
                bank_df  = apply_date_filter(bank_df,  _p_from, _p_to)
                erp_df   = apply_date_filter(erp_df,   _p_from, _p_to)
                if uncat_df is not None and not uncat_df.empty:
                    uncat_df = apply_date_filter(uncat_df, _p_from, _p_to)
                for key in ('company', 'period', 'period_from', 'period_to'):
                    if meta_dict.get(key):
                        erp_df[f'_{key}'] = meta_dict[key]
                logger.info(f"FY filter {_p_from}–{_p_to}: bank {before_bank}→{len(bank_df)}, erp {before_erp}→{len(erp_df)}")

        results_df, summary = reconcile_bank(bank_df, erp_df, uncat_df=uncat_df)
        for key in ('company', 'period', 'period_from', 'period_to'):
            if meta_dict.get(key) and not summary.get(key):
                summary[key] = meta_dict[key]
        try:
            user = _get_user(request)
            save_bank_run(summary,
                bank_filename=bank_file.filename or '',
                erp_filename=erp_file.filename or '',
                user_id=user['id'] if user else None,
                user_name=user['name'] if user else 'System',
                company_id=user.get('company_id') if user else None)
        except Exception as _log_err:
            logger.warning(f"Bank run log failed (non-fatal): {_log_err}")
        # Merge uncat stats into summary
        if uncat_summary:
            summary.update(uncat_summary)

        # ── AI Features (best-effort, non-fatal) ──────────────────────────
        cfr_narrative      = ''
        ai_classifications = []
        diff_explanations  = []
        try:
            cfr_narrative = await generate_cfr_narrative(summary)
        except Exception as _ai_err:
            logger.warning(f"CFR narrative failed (non-fatal): {_ai_err}")
        try:
            unmatched_bank_rows = [
                {
                    'id':          i,
                    'date':        str(row.get('Bank_Date', ''))[:10],
                    'direction':   row.get('Direction', ''),
                    'amount':      row.get('Bank_Amount', 0),
                    'description': str(row.get('Bank_Description', '')),
                    'ref_no':      str(row.get('Bank_Ref', '')),
                }
                for i, row in enumerate(
                    [r for r in df_to_json_safe(results_df)
                     if r.get('Status') == 'Unmatched in Bank'],
                    1
                )
            ]
            if unmatched_bank_rows:
                ai_classifications = await classify_unmatched_transactions(
                    unmatched_bank_rows,
                    company=summary.get('company', ''),
                )
        except Exception as _ai_err:
            logger.warning(f"AI classification failed (non-fatal): {_ai_err}")

        # ── Smart difference explanations for Review + Unmatched ERP ──────
        try:
            review_rows = [
                {
                    'id':           i,
                    'date':         str(row.get('Bank_Date', ''))[:10],
                    'direction':    row.get('Direction', ''),
                    'amount':       row.get('Bank_Amount', 0),
                    'bank_desc':    str(row.get('Bank_Description', '')),
                    'erp_desc':     str(row.get('ERP_Description', '')),
                    'amount_diff':  row.get('Amount_Diff', 0),
                    'match_method': str(row.get('Match_Method', '')),
                    'confidence':   row.get('Confidence_%', 0),
                    'status':       row.get('Status', ''),
                    'ref_no':       str(row.get('Bank_Ref', '')),
                }
                for i, row in enumerate(
                    [r for r in df_to_json_safe(results_df)
                     if r.get('Status') in ('Matched (Review)', 'Unmatched in ERP')],
                    1
                )
            ]
            if review_rows:
                diff_explanations = await explain_differences(
                    review_rows, company=summary.get('company', ''),
                )
        except Exception as _ai_err:
            logger.warning(f"Diff explanations failed (non-fatal): {_ai_err}")

        return {
            "results":            df_to_json_safe(results_df),
            "summary":            summary_to_json_safe(summary),
            "messages":           bank_messages + erp_messages + uncat_messages,
            "cfr_narrative":      cfr_narrative,
            "ai_classifications": ai_classifications,
            "diff_explanations":  diff_explanations,
        }
    except Exception as e:
        logger.error(f"Bank reconcile error: {e}", exc_info=True)
        raise HTTPException(status_code=500, detail=str(e))


@app.post("/api/bank-reconcile/download-excel")
async def bank_download_excel(
    bank_file:  UploadFile = File(...),
    erp_file:   UploadFile = File(...),
    uncat_file: Optional[UploadFile] = File(None),
):
    try:
        bank_bytes = await bank_file.read()
        erp_bytes  = await erp_file.read()
        bank_df, _ = load_bank_statement_from_bytes(bank_bytes, bank_file.filename or "bank.pdf")
        erp_df, _, erp_meta = load_erp_ledger_from_bytes(erp_bytes, erp_file.filename or "erp.xlsx")
        logger.info(f"[BANK-DL] Bank rows: {len(bank_df)}, ERP rows: {len(erp_df)}")
        if erp_df.empty:
            raise HTTPException(status_code=400, detail="ERP file returned 0 rows — cannot generate report")

        # Load and normalise uncategorized file if provided
        uncat_df_dl   = None
        uncat_fname   = ''
        uncat_summary_dl = {}
        if uncat_file and uncat_file.filename:
            uncat_bytes_dl = await uncat_file.read()
            uncat_df_raw_dl, _, uncat_meta_dl = load_uncategorized_from_bytes(
                uncat_bytes_dl, uncat_file.filename or "uncat.xlsx",
                account_number='', bank_filename=bank_file.filename or '',
            )
            uncat_df_dl  = uncat_df_raw_dl if (uncat_df_raw_dl is not None and not uncat_df_raw_dl.empty) else None
            uncat_fname  = uncat_file.filename or ''
            uncat_summary_dl = {
                'uncat_matched': uncat_meta_dl.get('matched_rows', 0),
                'uncat_total':   uncat_meta_dl.get('total_rows', 0),
            }
        # Inject company/period metadata — bank statement period takes priority
        if isinstance(erp_meta, dict):
            meta_dict = erp_meta
        else:
            meta_dict = {'company': str(erp_meta)} if erp_meta else {}
        if '_bank_period' in bank_df.columns and bank_df['_bank_period'].iloc[0]:
            meta_dict['period']      = bank_df['_bank_period'].iloc[0]
            meta_dict['period_from'] = bank_df['_bank_period_from'].iloc[0] if '_bank_period_from' in bank_df.columns else meta_dict.get('period_from', '')
            meta_dict['period_to']   = bank_df['_bank_period_to'].iloc[0]   if '_bank_period_to'   in bank_df.columns else meta_dict.get('period_to', '')
        if not meta_dict.get('company') and '_bank_account_name' in bank_df.columns:
            meta_dict['company'] = bank_df['_bank_account_name'].iloc[0]
        if not meta_dict.get('period') and not erp_df.empty and 'date' in erp_df.columns:
            from datetime import datetime as _dt
            dates = erp_df['date'].dropna()
            if not dates.empty:
                d_from = _dt.strptime(str(dates.min())[:10], '%Y-%m-%d')
                d_to   = _dt.strptime(str(dates.max())[:10], '%Y-%m-%d')
                meta_dict['period_from'] = d_from.strftime('%d/%m/%Y')
                meta_dict['period_to']   = d_to.strftime('%d/%m/%Y')
                from bank_reconciliation_logic import _smart_period_label
                meta_dict['period'] = _smart_period_label(d_from, d_to)
        for key in ('company', 'period', 'period_from', 'period_to'):
            if meta_dict.get(key):
                erp_df[f'_{key}'] = meta_dict[key]

        # ── FY Date Filter (same as /api/bank-reconcile) ──────────────────
        _p_from_dl, _p_to_dl = _get_period_bounds(meta_dict, bank_df, erp_df)
        if _p_from_dl and _p_to_dl:
            bank_df    = apply_date_filter(bank_df,    _p_from_dl, _p_to_dl)
            erp_df     = apply_date_filter(erp_df,     _p_from_dl, _p_to_dl)
            if uncat_df_dl is not None and not uncat_df_dl.empty:
                uncat_df_dl = apply_date_filter(uncat_df_dl, _p_from_dl, _p_to_dl)
            for key in ('company', 'period', 'period_from', 'period_to'):
                if meta_dict.get(key):
                    erp_df[f'_{key}'] = meta_dict[key]

        results_df, summary = reconcile_bank(bank_df, erp_df, uncat_df=uncat_df_dl)
        # Directly merge company/period into summary
        for key in ('company', 'period', 'period_from', 'period_to'):
            if meta_dict.get(key) and not summary.get(key):
                summary[key] = meta_dict[key]
        if uncat_summary_dl:
            summary.update(uncat_summary_dl)

        # ── AI Features (async, non-fatal if API unavailable) ─────────────
        import asyncio
        cfr_narrative     = ''
        ai_classifications = []
        try:
            cfr_narrative = await generate_cfr_narrative(summary)
        except Exception as _ai_e:
            logger.warning(f"CFO narrative skipped: {_ai_e}")
        try:
            # Prepare unmatched rows for classification
            from bank_reconciliation_logic import _get_amount, _dir as _bdir
            um_rows = []
            for idx, row in results_df[results_df['Status'] == 'Unmatched in Bank'].reset_index().iterrows():
                um_rows.append({
                    'id':          idx,
                    'date':        str(row.get('Bank_Date', ''))[:10],
                    'direction':   str(row.get('Direction', 'Cr')),
                    'amount':      float(row.get('Bank_Amount', 0) or 0),
                    'description': str(row.get('Bank_Description', '')),
                    'ref_no':      str(row.get('Bank_Ref', '')),
                })
            if um_rows:
                ai_classifications = await classify_unmatched_transactions(
                    um_rows, company=summary.get('company', ''))
        except Exception as _ai_e2:
            logger.warning(f"AI classification skipped: {_ai_e2}")

        excel = generate_bank_excel_report(results_df, summary,
                    bank_file.filename or '', erp_file.filename or '',
                    uncat_filename=uncat_fname,
                    cfr_narrative=cfr_narrative,
                    ai_classifications=ai_classifications if ai_classifications else None)
        co  = _safe_filename(summary.get('company') or 'Bank_Recon')
        per = _safe_filename(summary.get('period')  or __import__('datetime').datetime.now().strftime('%Y%m'))
        filename = f"Bank_Reconciliation_{co}_{per}.xlsx"
        return Response(
            content=excel,
            media_type="application/vnd.openxmlformats-officedocument.spreadsheetml.sheet",
            headers={"Content-Disposition": f"attachment; filename={filename}"}
        )
    except Exception as e:
        logger.error(f"Bank Excel download error: {e}")
        raise HTTPException(status_code=500, detail=str(e))


# ── Bulk Bank Reconciliation ─────────────────────────────────────────────────
# Process multiple bank+ERP file pairs in one request.
# Returns a zip archive with one Excel report per pair.

@app.post("/api/bank-reconcile/bulk")
async def bank_reconcile_bulk(
    request: Request,
    files:   List[UploadFile] = File(...),
):
    """
    Accepts any even number of files: [bank1, erp1, bank2, erp2, ...] OR
    a flat list of files where auto-detection pairs them by name similarity.

    Simpler contract: accept a JSON body describing pairs, then files.
    We use a simpler approach: caller sends files with names that encode
    their type, e.g. "BANK_clientA.csv" and "ERP_clientA.xlsx".
    Any file whose name starts with "BANK" (case-insensitive) is treated
    as a bank statement; "ERP" → ERP ledger.  Pairing is done by the
    remaining filename stem after the prefix.

    Returns a zip containing:
        - one Excel report per pair  (Bank_Reconciliation_<stem>.xlsx)
        - bulk_summary.json          (one line per pair: company, period, match_rate, duplicates)
    """
    import zipfile, json as _json

    bank_files: Dict[str, UploadFile] = {}
    erp_files:  Dict[str, UploadFile] = {}

    for f in files:
        name = f.filename or ''
        stem = name
        lo   = name.lower()
        if lo.startswith('bank_') or lo.startswith('bank-'):
            stem = name[5:]
            bank_files[stem] = f
        elif lo.startswith('erp_') or lo.startswith('erp-'):
            stem = name[4:]
            erp_files[stem] = f
        else:
            # Fallback: auto-detect using the bank statement loader heuristic
            # (if it loads without error it is a bank statement, else ERP)
            bank_files[name] = f   # best-effort — user should use prefix convention

    if not bank_files:
        raise HTTPException(400, detail=(
            "No files detected. Name bank files BANK_<client>.csv and "
            "ERP files ERP_<client>.xlsx so the server can pair them."))

    zip_buf  = io.BytesIO()
    summary_lines = []
    user = _get_user(request)

    with zipfile.ZipFile(zip_buf, 'w', zipfile.ZIP_DEFLATED) as zf:
        for stem, bf in bank_files.items():
            ef = erp_files.get(stem)
            if ef is None:
                # Try fuzzy match on stem
                for k in erp_files:
                    if k.replace(' ', '_').lower() in stem.lower() or stem.lower() in k.lower():
                        ef = erp_files[k]
                        break
            if ef is None:
                summary_lines.append({'file': stem, 'status': 'skipped',
                                      'reason': 'no matching ERP file found'})
                continue

            try:
                bank_bytes = await bf.read()
                erp_bytes  = await ef.read()
                bank_df, _ = load_bank_statement_from_bytes(bank_bytes, bf.filename or 'bank.csv')
                erp_df, _, erp_meta = load_erp_ledger_from_bytes(erp_bytes, ef.filename or 'erp.xlsx')

                # Period metadata
                if isinstance(erp_meta, dict):
                    meta_dict = erp_meta
                else:
                    meta_dict = {'company': str(erp_meta)} if erp_meta else {}
                if '_bank_period' in bank_df.columns and bank_df['_bank_period'].iloc[0]:
                    meta_dict['period']      = bank_df['_bank_period'].iloc[0]
                    meta_dict['period_from'] = bank_df.get('_bank_period_from', pd.Series([''])).iloc[0]
                    meta_dict['period_to']   = bank_df.get('_bank_period_to',   pd.Series([''])).iloc[0]
                for key in ('company', 'period', 'period_from', 'period_to'):
                    if meta_dict.get(key):
                        erp_df[f'_{key}'] = meta_dict[key]

                # FY filter
                _p_from, _p_to = _get_period_bounds(meta_dict, bank_df, erp_df)
                if _p_from and _p_to:
                    bank_df = apply_date_filter(bank_df, _p_from, _p_to)
                    erp_df  = apply_date_filter(erp_df,  _p_from, _p_to)
                    for key in ('company', 'period', 'period_from', 'period_to'):
                        if meta_dict.get(key):
                            erp_df[f'_{key}'] = meta_dict[key]

                results_df, summary = reconcile_bank(bank_df, erp_df)
                for key in ('company', 'period', 'period_from', 'period_to'):
                    if meta_dict.get(key) and not summary.get(key):
                        summary[key] = meta_dict[key]

                # AI narrative (best-effort)
                cfr = ''
                try:
                    cfr = await generate_cfr_narrative(summary)
                except Exception:
                    pass

                excel_bytes = generate_bank_excel_report(
                    results_df, summary,
                    bf.filename or '', ef.filename or '',
                    cfr_narrative=cfr)

                co  = _safe_filename(summary.get('company') or stem.split('.')[0])
                per = _safe_filename(summary.get('period')  or datetime.now().strftime('%Y%m'))
                fname = f"Bank_Reconciliation_{co}_{per}.xlsx"
                zf.writestr(fname, excel_bytes)

                dups = summary.get('duplicates', [])
                summary_lines.append({
                    'file':       stem,
                    'company':    summary.get('company', ''),
                    'period':     summary.get('period',  ''),
                    'match_rate': summary.get('match_rate', 0),
                    'unmatched_bank': summary.get('unmatched_bank', 0),
                    'unmatched_erp':  summary.get('unmatched_erp',  0),
                    'duplicates': len(dups),
                    'duplicate_excess': sum(d.get('total_excess', 0) for d in dups),
                    'status':     'ok',
                    'report':     fname,
                })

                try:
                    save_bank_run(summary,
                        bank_filename=bf.filename or '',
                        erp_filename=ef.filename or '',
                        user_id=user['id'] if user else None,
                        user_name=user['name'] if user else 'System',
                        company_id=user.get('company_id') if user else None)
                except Exception:
                    pass

            except Exception as exc:
                logger.error(f"Bulk pair {stem}: {exc}", exc_info=True)
                summary_lines.append({'file': stem, 'status': 'error', 'reason': str(exc)})

        zf.writestr('bulk_summary.json', _json.dumps(summary_lines, indent=2, ensure_ascii=False))

    zip_buf.seek(0)
    ts = datetime.now().strftime('%Y%m%d_%H%M')
    return Response(
        content=zip_buf.read(),
        media_type='application/zip',
        headers={'Content-Disposition': f'attachment; filename=BulkRecon_{ts}.zip'}
    )


# ── Auth Endpoints ────────────────────────────────────────────────────────────

@app.post("/api/auth/register")
async def api_register(request: Request):
    """Self-registration — pending approval, alerts super admin."""
    data = await request.json()
    name         = (data.get("name") or "").strip()
    email        = (data.get("email") or "").strip()
    password     = data.get("password") or ""
    company_name = (data.get("company_name") or "").strip()
    if not all([name, email, password, company_name]):
        raise HTTPException(status_code=400, detail="All fields required")
    result = db_register(name, email, password, company_name)
    if not result["ok"]:
        raise HTTPException(status_code=400, detail=result["error"])
    # Auto-login the new user (14-day Professional trial begins)
    login_result = db_login(email, password,
                            ip=request.client.host if request.client else "")
    try:
        send_registration_alert(
            name=name, email=email, company=company_name,
            registered_at=datetime.now().strftime("%d-%m-%Y %H:%M:%S")
        )
    except Exception as _em:
        logger.warning(f"Registration alert failed: {_em}")
    if login_result.get("ok"):
        resp = JSONResponse(content={
            "ok": True, "pending": False,
            "user": login_result["user"],
            "token": login_result["token"],
            "message": "Welcome to FinRecon. Your 14-day Professional trial has started."
        })
        resp.set_cookie("recon_token", login_result["token"],
                        httponly=True, samesite="lax", max_age=43200)
        return resp
    return JSONResponse(content={
        "ok": True, "pending": False,
        "message": "Registration complete. Please log in."
    })

@app.post("/api/auth/login")
async def api_login(request: Request):
    data   = await request.json()
    result = db_login(data.get("email",""), data.get("password",""),
                      ip=request.client.host if request.client else "")
    if not result["ok"]:
        raise HTTPException(status_code=401, detail=result["error"])
    # Alert super admin when super admin account logs in
    if result["user"].get("role") == "super_admin":
        try:
            from email_service import _send, _base_template, _load_config
            cfg = _load_config()
            dev = cfg.get("developer_email", cfg.get("sender_email",""))
            if dev:
                ip  = request.client.host if request.client else "unknown"
                ts  = datetime.now().strftime("%d-%m-%Y %H:%M:%S")
                html = _base_template(f"""
<h2>Super Admin Login</h2>
<p>The super admin account just logged in.</p>
<div class="cred-box">
  <div class="cred-row"><span class="cred-label">Time</span><span class="cred-value">{ts}</span></div>
  <div class="cred-row"><span class="cred-label">IP</span><span class="cred-value">{ip}</span></div>
</div>
<div class="warn">⚠ If this wasn't you, change your FINRECON_SUPER_KEY immediately.</div>
""")
                _send(dev, "[FinRecon] Super Admin Login Alert", html)
        except Exception as _e:
            logger.warning(f"SA login alert failed: {_e}")
    resp = JSONResponse(content={"ok": True, "user": result["user"], "token": result["token"]})
    resp.set_cookie("recon_token", result["token"],
                    httponly=True, samesite="lax", max_age=43200)
    return resp

@app.post("/api/auth/logout")
async def api_logout(request: Request):
    token = request.cookies.get("recon_token","")
    db_logout(token)
    resp = JSONResponse(content={"ok": True})
    resp.delete_cookie("recon_token")
    return resp

@app.get("/api/auth/me")
async def api_me(request: Request):
    user = _get_user(request)
    if not user:
        raise HTTPException(status_code=401, detail="Not logged in")
    return user

@app.post("/api/auth/change-password")
async def api_change_password(request: Request):
    user = _require_user(request)
    data = await request.json()
    result = change_password(user["id"], data.get("old_password",""), data.get("new_password",""))
    if not result["ok"]:
        raise HTTPException(status_code=400, detail=result["error"])
    return {"ok": True}

@app.get("/api/auth/users")
async def api_list_users(request: Request):
    user = _require_user(request)
    manageable = {"super_admin", "company_admin", "sub_admin"}
    if user["role"] not in manageable:
        raise HTTPException(status_code=403, detail="No permission")
    return {"users": list_users(user)}

@app.post("/api/auth/users")
async def api_create_user(request: Request):
    admin = _require_user(request)
    allowed_creators = {"super_admin", "company_admin", "sub_admin"}
    if admin["role"] not in allowed_creators:
        raise HTTPException(status_code=403, detail="No permission")
    data = await request.json()
    role = data.get("role","viewer")
    # sub_admin can only create viewers
    if admin["role"] == "sub_admin" and role not in ("viewer",):
        raise HTTPException(status_code=403, detail="Sub-admin can only create viewers")
    result = create_user(
        data["name"], data["email"], data["password"], role,
        company_id=admin.get("company_id"),
        created_by=admin["id"]
    )
    if not result["ok"]:
        raise HTTPException(status_code=400, detail=result["error"])
    # Send credentials email (non-fatal)
    try:
        send_account_created_email(
            to_email   = data["email"],
            name       = data["name"],
            company    = admin.get("company_name", ""),
            role       = role,
            password   = data["password"],
            created_by = admin["name"]
        )
    except Exception as _em:
        logger.warning(f"Account email failed: {_em}")
    return {"ok": True}

@app.post("/api/auth/forgot-password")
async def api_forgot_password(request: Request):
    """Generate temp password, update in DB, email it. Always returns 200."""
    data  = await request.json()
    email = (data.get("email") or "").strip()
    if not email:
        return {"ok": True}
    result = forgot_password(email)
    if result.get("found"):
        try:
            send_forgot_password_email(result["email"], result["name"],
                                       result["temp_password"])
        except Exception as _em:
            logger.warning(f"Forgot password email failed: {_em}")
    return {"ok": True}  # always 200 — never reveal if email exists


@app.post("/api/auth/users/{user_id}/reset-password")
async def api_admin_reset_password(user_id: int, request: Request):
    """Admin sets a temporary password for a user."""
    admin = _require_user(request)
    data  = await request.json()
    temp_password = (data.get("password") or "").strip()
    if not temp_password:
        raise HTTPException(status_code=400, detail="Password required")
    result = admin_reset_password(user_id, temp_password, admin)
    if not result["ok"]:
        raise HTTPException(status_code=403, detail=result["error"])
    try:
        send_temp_password_email(
            to_email  = result["email"],
            name      = result["name"],
            company   = admin.get("company_name", ""),
            temp_password = temp_password,
            reset_by  = admin["name"]
        )
    except Exception as _em:
        logger.warning(f"Temp password email failed: {_em}")
    return {"ok": True}


@app.patch("/api/auth/users/{user_id}/toggle")
async def api_toggle_user(user_id: int, request: Request):
    admin = _require_user(request)
    result = toggle_user_active(user_id, admin)
    if not result["ok"]:
        raise HTTPException(status_code=403, detail=result["error"])
    return result


@app.get("/api/auth/pending")
async def api_pending_users(request: Request):
    """Super admin only — list all registrations awaiting approval."""
    user = _require_user(request)
    if user["role"] != "super_admin":
        raise HTTPException(status_code=403, detail="Super admin only")
    return {"users": get_pending_users()}


@app.post("/api/auth/users/{user_id}/approve")
async def api_approve_user(user_id: int, request: Request):
    admin  = _require_user(request)
    result = approve_user(user_id, admin)
    if not result["ok"]:
        raise HTTPException(status_code=403, detail=result["error"])
    try:
        from recon_db import _conn as _db_conn
        with _db_conn() as _con:
            _row = _con.execute(
                "SELECT u.name, c.name AS company_name FROM users u"
                " LEFT JOIN companies c ON u.company_id=c.id WHERE u.id=?", (user_id,)
            ).fetchone()
        if _row:
            send_approval_email(result["email"], _row["name"], _row["company_name"] or "")
    except Exception as _em:
        logger.warning(f"Approval email failed: {_em}")
    return {"ok": True}


@app.post("/api/auth/users/{user_id}/reject")
async def api_reject_user(user_id: int, request: Request):
    admin  = _require_user(request)
    data   = await request.json()
    reason = (data.get("reason") or "").strip()
    result = reject_user(user_id, admin, reason)
    if not result["ok"]:
        raise HTTPException(status_code=403, detail=result["error"])
    try:
        send_rejection_email(result["email"], result["name"], "", reason)
    except Exception as _em:
        logger.warning(f"Rejection email failed: {_em}")
    return {"ok": True}


@app.delete("/api/auth/users/{user_id}")
async def api_delete_user(user_id: int, request: Request):
    """Soft-delete a user. Data preserved, account anonymised."""
    admin  = _require_user(request)
    result = delete_user(user_id, admin)
    if not result["ok"]:
        raise HTTPException(status_code=403, detail=result["error"])
    return {"ok": True}


@app.post("/api/auth/users/{user_id}/restore")
async def api_restore_user(user_id: int, request: Request):
    """Super admin restores a soft-deleted user. Requires new email."""
    admin     = _require_user(request)
    data      = await request.json()
    new_email = (data.get("email") or "").strip()
    result    = restore_user(user_id, new_email, admin)
    if not result["ok"]:
        raise HTTPException(status_code=403, detail=result["error"])
    return {"ok": True, "user_id": user_id, "email": new_email}


@app.get("/api/admin/error-log")
async def api_error_log(request: Request):
    """Super admin only — view recent reconciliation errors."""
    user = _require_user(request)
    if user["role"] != "super_admin":
        raise HTTPException(status_code=403, detail="Super admin only")
    return {"errors": get_error_log(limit=100)}


@app.get("/api/auth/companies")
async def api_companies(request: Request):
    user = _require_user(request)
    if user["role"] != "super_admin":
        raise HTTPException(status_code=403, detail="Super admin only")
    return {"companies": get_all_companies()}


# ── History / Log Endpoints ────────────────────────────────────────────────────

@app.get("/api/history/bank")
async def api_bank_history(request: Request):
    user = _require_user(request)
    return {"runs": get_bank_runs(requesting_user=user)}

@app.get("/api/history/bank/{run_id}/download")
async def api_bank_redownload(run_id: str, request: Request):
    """Re-download a bank recon Excel from history by run_id."""
    user = _require_user(request)
    summary = get_bank_run_summary(run_id)
    if not summary:
        raise HTTPException(status_code=404, detail="Run not found")
    try:
        bank_fn = summary.get("_bank_filename", "")
        erp_fn  = summary.get("_erp_filename", "")
        excel   = generate_bank_excel_report(pd.DataFrame(), summary,
                                             bank_filename=bank_fn,
                                             erp_filename=erp_fn)
        co  = _safe_filename(summary.get("company", "Report"))
        per = _safe_filename(summary.get("period", "").replace(" ", "_"))
        return Response(
            content=excel,
            media_type="application/vnd.openxmlformats-officedocument.spreadsheetml.sheet",
            headers={"Content-Disposition": f"attachment; filename=Bank_Recon_{co}_{per}.xlsx"}
        )
    except Exception as e:
        raise HTTPException(status_code=500, detail=str(e))

@app.get("/api/history/gst")
async def api_gst_history(request: Request):
    """Return GST reconciliation run history for the current user/company."""
    user = _require_user(request)
    try:
        from logger_service import get_run_log, get_all_gstins
        gstins = get_all_gstins()
        runs = []
        for gstin in gstins:
            for run in get_run_log(gstin):
                # Data isolation: super_admin sees all; others see their company only
                if user["role"] != "super_admin":
                    company = user.get("company_name", "")
                    if run.get("company") and company and \
                       run["company"].lower() != company.lower():
                        continue
                run["gstin"] = gstin
                runs.append(run)
        runs.sort(key=lambda r: r.get("run_date", ""), reverse=True)
        return {"runs": runs[:50]}
    except Exception as e:
        logger.warning(f"GST history load failed: {e}")
        return {"runs": []}

@app.get("/api/history/payment")
async def api_payment_history(request: Request):
    user = _require_user(request)
    return {"runs": get_payment_runs(requesting_user=user)}

@app.get("/api/history/payment/{run_id}/download")
async def api_payment_redownload(run_id: str, request: Request):
    user = _require_user(request)
    data = get_payment_run_data(run_id)
    if not data:
        raise HTTPException(status_code=404, detail="Run not found")
    try:
        from pr_report import generate_report
        excel = generate_report(data)
        co  = (data.get("company") or "Report").replace(" ","_")
        per = (data.get("period")  or "").replace(" ","_")
        return Response(
            content=excel,
            media_type="application/vnd.openxmlformats-officedocument.spreadsheetml.sheet",
            headers={"Content-Disposition": f"attachment; filename=Payment_Recon_{co}_{per}.xlsx"}
        )
    except Exception as e:
        raise HTTPException(status_code=500, detail=str(e))

@app.get("/api/dashboard")
async def api_dashboard(request: Request):
    user = _require_user(request)
    company = None if user['role'] == 'super_admin' else user.get('company_name')
    return get_dashboard_summary(company=company)

@app.get("/api/trend/bank")
async def api_bank_trend(request: Request, months: int = 6):
    user = _require_user(request)
    company = None if user["role"] == "super_admin" else user.get("company_name","")
    return {"trend": get_trend_data(company, "bank", months)}

@app.get("/api/trend/payment")
async def api_payment_trend(request: Request, months: int = 6):
    user = _require_user(request)
    company = None if user["role"] == "super_admin" else user.get("company_name","")
    return {"trend": get_trend_data(company, "payment", months)}

@app.get("/api/bank/{run_id}/gap-diagnosis")
async def api_gap_diagnosis(run_id: str, request: Request):
    """
    Return the gap diagnosis for a completed bank reconciliation run.
    The diagnosis itemises every unmatched entry, detects ERP duplicates,
    and provides an arithmetic proof + prioritised action list.
    """
    user = _require_user(request)
    import json as _json
    from recon_db import get_bank_run_summary
    summary = get_bank_run_summary(run_id)
    if not summary:
        raise HTTPException(status_code=404, detail="Run not found")
    # gap_diagnosis is stored inside summary_json
    full_summary = {}
    if summary.get("summary_json"):
        try:
            full_summary = _json.loads(summary["summary_json"])
        except Exception:
            pass
    gap_diag = full_summary.get("gap_diagnosis")
    if not gap_diag:
        return JSONResponse({"ok": False, "message": "No gap diagnosis available for this run. "
                             "Re-run the reconciliation to generate one."}, status_code=404)
    return {"run_id": run_id, "gap_diagnosis": gap_diag}


@app.get("/api/bank/opening-balance")
async def api_opening_balance(request: Request, company: str, period_from: str):
    _require_user(request)
    balance = get_bank_opening_balance(company, period_from)
    return {"opening_balance": balance, "found": balance is not None}



# ── Profile Endpoints ─────────────────────────────────────────────────────────

@app.get("/profile", response_class=HTMLResponse)
async def serve_profile():
    return _serve_html("profile.html")

@app.post("/api/auth/profile/name")
async def api_update_name(request: Request):
    user = _require_user(request)
    data = await request.json()
    result = update_profile_name(user["id"], data.get("name", ""))
    if not result["ok"]:
        raise HTTPException(status_code=400, detail=result["error"])
    return {"ok": True}

@app.post("/api/auth/profile/email")
async def api_change_email(request: Request):
    user = _require_user(request)
    data = await request.json()
    result = change_email(user["id"], data.get("new_email", ""), data.get("password", ""))
    if not result["ok"]:
        raise HTTPException(status_code=400, detail=result["error"])
    return {"ok": True}

@app.post("/api/auth/profile/password")
async def api_profile_change_password(request: Request):
    user = _require_user(request)
    data = await request.json()
    result = change_password(user["id"], data.get("old_password", ""), data.get("new_password", ""))
    if not result["ok"]:
        raise HTTPException(status_code=400, detail=result["error"])
    return {"ok": True}




# ── Recurring Issues API ──────────────────────────────────────────────────────

@app.get("/api/recurring-issues")
async def api_recurring_issues(request: Request):
    """Return patterns that have recurred across multiple recon periods."""
    user       = _require_user(request)
    company_id = user.get("company_id")
    if not company_id:
        return {"issues": [], "total": 0}
    bank_issues    = get_recurring_bank_issues(company_id)
    payment_issues = get_recurring_payment_issues(company_id)
    all_issues     = bank_issues + payment_issues
    sev = {"HIGH": 0, "MEDIUM": 1, "LOW": 2}
    all_issues.sort(key=lambda x: (sev.get(x["severity"], 3), -x.get("occurrences", 0)))
    return {"issues": all_issues, "total": len(all_issues)}


# ── Journal Entries API ───────────────────────────────────────────────────────

@app.post("/api/journal-entries")
async def api_journal_entries(request: Request):
    """Generate suggested journal vouchers from AI-classified unmatched transactions."""
    _require_user(request)
    data         = await request.json()
    classified   = data.get("ai_classifications", [])
    orig_rows    = data.get("unmatched_rows", [])
    bank_account = data.get("bank_account", "Bank A/c")

    orig_map = {r.get("id"): r for r in orig_rows}
    merged   = []
    for cls in classified:
        row = dict(cls)
        orig = orig_map.get(cls.get("id"), {})
        row.setdefault("date",        orig.get("date", ""))
        row.setdefault("direction",   orig.get("direction", "Dr"))
        row.setdefault("amount",      orig.get("amount", 0))
        row.setdefault("ref_no",      orig.get("ref_no", ""))
        row.setdefault("description", orig.get("description", ""))
        merged.append(row)

    entries = generate_journal_entries(merged, bank_account=bank_account)
    return {
        "entries":       entries,
        "total":         len(entries),
        "ready_to_post": sum(1 for e in entries if e.get("ready_to_post")),
    }


# ── Client Management API ─────────────────────────────────────────────────────
# Hierarchy: CA firm (company) → Clients → Runs
# All endpoints require authentication. Users can only access clients
# within their own company workspace.

@app.get("/api/clients")
async def api_list_clients(request: Request, include_inactive: bool = False):
    """List all clients for the current user's company."""
    user = _require_user(request)
    company_id = user.get("company_id")
    if not company_id and user["role"] != "super_admin":
        raise HTTPException(status_code=400, detail="No company workspace found")
    clients = list_clients(company_id, include_inactive=include_inactive)
    return {"clients": clients, "total": len(clients)}


@app.post("/api/clients")
async def api_create_client(request: Request):
    """Create a new client in the current user's company workspace."""
    user = _require_user(request)
    if user["role"] not in {"super_admin", "company_admin", "user"}:
        raise HTTPException(status_code=403, detail="No permission to create clients")
    company_id = user.get("company_id")
    if not company_id:
        raise HTTPException(status_code=400, detail="No company workspace found")
    data = await request.json()
    name = (data.get("name") or "").strip()
    if not name:
        raise HTTPException(status_code=400, detail="Client name is required")
    result = create_client(
        name=name,
        company_id=company_id,
        created_by=user["id"],
        gstin=data.get("gstin", ""),
        pan=data.get("pan", ""),
        contact_name=data.get("contact_name", ""),
        contact_email=data.get("contact_email", ""),
        industry=data.get("industry", ""),
        notes=data.get("notes", ""),
    )
    if not result["ok"]:
        raise HTTPException(status_code=400, detail=result["error"])
    return result


@app.get("/api/clients/{client_id}")
async def api_get_client(client_id: int, request: Request):
    """Get a single client's details and latest run summary."""
    user = _require_user(request)
    company_id = user.get("company_id")
    client = get_client(client_id, company_id)
    if not client:
        raise HTTPException(status_code=404, detail="Client not found")
    summary = get_client_summary(client_id, company_id)
    return {"client": client, "summary": summary}


@app.put("/api/clients/{client_id}")
async def api_update_client(client_id: int, request: Request):
    """Update client details."""
    user = _require_user(request)
    if user["role"] not in {"super_admin", "company_admin", "user"}:
        raise HTTPException(status_code=403, detail="No permission")
    company_id = user.get("company_id")
    data = await request.json()
    result = update_client(
        client_id=client_id,
        company_id=company_id,
        name=data.get("name"),
        gstin=data.get("gstin"),
        pan=data.get("pan"),
        contact_name=data.get("contact_name"),
        contact_email=data.get("contact_email"),
        industry=data.get("industry"),
        notes=data.get("notes"),
    )
    if not result["ok"]:
        raise HTTPException(status_code=400, detail=result["error"])
    return result


@app.patch("/api/clients/{client_id}/toggle")
async def api_toggle_client(client_id: int, request: Request):
    """Toggle a client active/inactive."""
    user = _require_user(request)
    company_id = user.get("company_id")
    result = toggle_client_active(client_id, company_id)
    if not result["ok"]:
        raise HTTPException(status_code=404, detail=result["error"])
    return result


@app.get("/api/clients/{client_id}/runs")
async def api_client_runs(client_id: int, request: Request):
    """Get all reconciliation runs for a specific client."""
    user = _require_user(request)
    company_id = user.get("company_id")
    runs = get_client_runs(client_id, company_id)
    return runs


@app.get("/api/clients/{client_id}/summary")
async def api_client_summary(client_id: int, request: Request):
    """Latest run per module for a client — used by client cards."""
    user = _require_user(request)
    company_id = user.get("company_id")
    summary = get_client_summary(client_id, company_id)
    if not summary:
        raise HTTPException(status_code=404, detail="Client not found")
    return summary


# ── Router includes (refactored modules) ─────────────────────────────────────
from routers.auth    import router as auth_router
from routers.admin   import router as admin_router
from routers.clients import router as clients_router
from routers.exports import router as exports_router
app.include_router(auth_router)
app.include_router(admin_router)
app.include_router(clients_router)
app.include_router(exports_router)


# ── Module 04: TDS/TCS Reconciliation ─────────────────────────────────────────

@app.post("/api/tds-reconcile")
async def tds_reconcile(
    request:      Request,
    form_26as:    UploadFile = File(...),
    books_file:   UploadFile = File(...),
):
    """
    Reconcile Form 26AS (TRACES) against Books TDS/TCS ledger.
    Returns JSON with results + summary.
    """
    user = _require_user(request)
    try:
        bytes_26as  = await form_26as.read()
        bytes_books = await books_file.read()

        df_26as,  msgs_26as  = load_26as_from_bytes(bytes_26as,  form_26as.filename  or "26as.xlsx")
        df_books, msgs_books = load_tds_books_from_bytes(bytes_books, books_file.filename or "books.xlsx")

        if df_26as.empty and df_books.empty:
            raise HTTPException(status_code=400,
                detail="Both files returned 0 rows — check file format")

        results_df, summary = reconcile_tds(df_26as, df_books)

        # Audit trail
        try:
            from recon_db import log_audit_event, save_bank_run
            run_id = summary.get("run_id", "TDS-" + datetime.now().strftime("%Y%m%d%H%M%S"))
            log_audit_event(
                module="tds", run_id=run_id,
                company=user.get("company_name", ""),
                period=datetime.now().strftime("%b %Y"),
                input_files={
                    form_26as.filename: bytes_26as,
                    books_file.filename: bytes_books,
                },
                user=user,
                ip_address=request.client.host if request.client else "",
                notes=f"26AS entries={summary['total_26as_entries']} "
                      f"books={summary['total_books_entries']} "
                      f"matched={summary['fully_matched']}",
            )
        except Exception as _ae:
            logger.warning(f"TDS audit log failed (non-fatal): {_ae}")

        results_list = results_df.to_dict("records") if not results_df.empty else []
        return {
            "results":  results_list,
            "summary":  summary,
            "messages": msgs_26as + msgs_books,
        }
    except HTTPException:
        raise
    except Exception as exc:
        logger.error(f"TDS reconcile error: {exc}", exc_info=True)
        raise HTTPException(status_code=500, detail=str(exc))


@app.post("/api/tds-reconcile/download")
async def tds_download(
    request:    Request,
    form_26as:  UploadFile = File(...),
    books_file: UploadFile = File(...),
):
    """Run TDS reconciliation and return Excel report directly."""
    user = _require_user(request)
    bytes_26as  = await form_26as.read()
    bytes_books = await books_file.read()

    df_26as,  _ = load_26as_from_bytes(bytes_26as,  form_26as.filename  or "26as.xlsx")
    df_books, _ = load_tds_books_from_bytes(bytes_books, books_file.filename or "books.xlsx")

    results_df, summary = reconcile_tds(df_26as, df_books)
    import io as _io
    buf = _io.BytesIO()
    generate_tds_excel_report(results_df, summary, buf)
    buf.seek(0)
    company = user.get("company_name", "").replace(" ", "_")
    period  = datetime.now().strftime("%b_%Y")
    fname   = f"TDS_Recon_{company}_{period}.xlsx"
    from fastapi.responses import StreamingResponse as SR
    return SR(buf,
              media_type="application/vnd.openxmlformats-officedocument.spreadsheetml.sheet",
              headers={"Content-Disposition": f'attachment; filename="{fname}"'})


if __name__ == "__main__":
    import threading

    # Open browser in background (NON-blocking)
    threading.Thread(target=open_browser).start()

    # 🚫 DO NOT start watchdog for now
    # threading.Thread(target=_watchdog).start()

    # ✅ Run server in MAIN thread
    uvicorn.run(
        app,
        host="127.0.0.1",
        port=8000,
        log_level="info"
    )