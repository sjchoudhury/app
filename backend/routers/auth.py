"""routers/auth.py — Authentication, user management, profile endpoints."""
from fastapi import APIRouter, Request, HTTPException
from fastapi.responses import JSONResponse
from datetime import datetime
import logging

from recon_db import (
    login as db_login, logout as db_logout, register as db_register,
    create_user, list_users, change_password, toggle_user_active,
    get_all_companies, forgot_password, admin_reset_password,
    get_pending_users, approve_user, reject_user, delete_user, restore_user,
    change_email, update_profile_name, get_error_log,
)
from email_service import (
    send_account_created_email, send_registration_alert,
    send_forgot_password_email, send_temp_password_email,
    send_approval_email, send_rejection_email,
)
from ._deps import require_user, get_user

logger = logging.getLogger(__name__)
router = APIRouter(prefix="/api/auth", tags=["auth"])


@router.post("/register")
async def api_register(request: Request):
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
    try:
        send_registration_alert(name=name, email=email, company=company_name,
                                 registered_at=datetime.now().strftime("%d-%m-%Y %H:%M:%S"))
    except Exception as e:
        logger.warning(f"Registration alert failed: {e}")
    return JSONResponse({"ok": True, "pending": True,
                         "message": "Registration submitted. You will receive an email once approved."})


@router.post("/login")
async def api_login(request: Request):
    data   = await request.json()
    result = db_login(data.get("email", ""), data.get("password", ""),
                      ip=request.client.host if request.client else "")
    if not result["ok"]:
        raise HTTPException(status_code=401, detail=result["error"])
    if result["user"].get("role") == "super_admin":
        try:
            from email_service import _send, _base_template, _load_config
            cfg = _load_config()
            dev = cfg.get("developer_email", cfg.get("sender_email", ""))
            if dev:
                ip = request.client.host if request.client else "unknown"
                ts = datetime.now().strftime("%d-%m-%Y %H:%M:%S")
                html = _base_template(f"""<h2>Super Admin Login</h2>
<p>The super admin account just logged in.</p>
<div class="cred-box">
  <div class="cred-row"><span class="cred-label">Time</span><span class="cred-value">{ts}</span></div>
  <div class="cred-row"><span class="cred-label">IP</span><span class="cred-value">{ip}</span></div>
</div>
<div class="warn">If this wasn't you, change your FINRECON_SUPER_KEY immediately.</div>""")
                _send(dev, "[FinRecon] Super Admin Login Alert", html)
        except Exception as e:
            logger.warning(f"SA login alert failed: {e}")
    resp = JSONResponse({"ok": True, "user": result["user"]})
    resp.set_cookie("recon_token", result["token"], httponly=True, samesite="lax", max_age=43200)
    return resp


@router.post("/logout")
async def api_logout(request: Request):
    token = request.cookies.get("recon_token", "")
    db_logout(token)
    resp = JSONResponse({"ok": True})
    resp.delete_cookie("recon_token")
    return resp


@router.get("/me")
async def api_me(request: Request):
    user = get_user(request)
    if not user:
        raise HTTPException(status_code=401, detail="Not logged in")
    return user


@router.post("/change-password")
async def api_change_password(request: Request):
    user   = require_user(request)
    data   = await request.json()
    result = change_password(user["id"], data.get("old_password", ""), data.get("new_password", ""))
    if not result["ok"]:
        raise HTTPException(status_code=400, detail=result["error"])
    return {"ok": True}


@router.get("/users")
async def api_list_users(request: Request):
    user = require_user(request)
    if user["role"] not in ("super_admin", "company_admin", "sub_admin"):
        raise HTTPException(status_code=403, detail="No permission")
    return {"users": list_users(user)}


@router.post("/users")
async def api_create_user(request: Request):
    admin = require_user(request)
    if admin["role"] not in ("super_admin", "company_admin", "sub_admin"):
        raise HTTPException(status_code=403, detail="No permission")
    data = await request.json()
    role = data.get("role", "viewer")
    if admin["role"] == "sub_admin" and role not in ("viewer",):
        raise HTTPException(status_code=403, detail="Sub-admin can only create viewers")
    result = create_user(data["name"], data["email"], data["password"], role,
                         company_id=admin.get("company_id"), created_by=admin["id"])
    if not result["ok"]:
        raise HTTPException(status_code=400, detail=result["error"])
    try:
        send_account_created_email(to_email=data["email"], name=data["name"],
                                    company=admin.get("company_name", ""), role=role,
                                    password=data["password"], created_by=admin["name"])
    except Exception as e:
        logger.warning(f"Account email failed: {e}")
    return {"ok": True}


@router.post("/forgot-password")
async def api_forgot_password(request: Request):
    data  = await request.json()
    email = (data.get("email") or "").strip()
    if not email:
        return {"ok": True}
    result = forgot_password(email)
    if result.get("found"):
        try:
            send_forgot_password_email(result["email"], result["name"], result["temp_password"])
        except Exception as e:
            logger.warning(f"Forgot password email failed: {e}")
    return {"ok": True}


@router.post("/users/{user_id}/reset-password")
async def api_admin_reset_password(user_id: int, request: Request):
    admin = require_user(request)
    data  = await request.json()
    temp_password = (data.get("password") or "").strip()
    if not temp_password:
        raise HTTPException(status_code=400, detail="Password required")
    result = admin_reset_password(user_id, temp_password, admin)
    if not result["ok"]:
        raise HTTPException(status_code=403, detail=result["error"])
    try:
        send_temp_password_email(to_email=result["email"], name=result["name"],
                                  company=admin.get("company_name", ""),
                                  temp_password=temp_password, reset_by=admin["name"])
    except Exception as e:
        logger.warning(f"Temp password email failed: {e}")
    return {"ok": True}


@router.patch("/users/{user_id}/toggle")
async def api_toggle_user(user_id: int, request: Request):
    admin  = require_user(request)
    result = toggle_user_active(user_id, admin)
    if not result["ok"]:
        raise HTTPException(status_code=403, detail=result["error"])
    return result


@router.get("/pending")
async def api_pending_users(request: Request):
    user = require_user(request)
    if user["role"] != "super_admin":
        raise HTTPException(status_code=403, detail="Super admin only")
    return {"users": get_pending_users()}


@router.post("/users/{user_id}/approve")
async def api_approve_user(user_id: int, request: Request):
    admin  = require_user(request)
    result = approve_user(user_id, admin)
    if not result["ok"]:
        raise HTTPException(status_code=403, detail=result["error"])
    try:
        from recon_db import _conn as _db_conn
        with _db_conn() as con:
            row = con.execute(
                "SELECT u.name, c.name AS company_name FROM users u"
                " LEFT JOIN companies c ON u.company_id=c.id WHERE u.id=?", (user_id,)
            ).fetchone()
        if row:
            send_approval_email(result["email"], row["name"], row["company_name"] or "")
    except Exception as e:
        logger.warning(f"Approval email failed: {e}")
    return {"ok": True}


@router.post("/users/{user_id}/reject")
async def api_reject_user(user_id: int, request: Request):
    admin  = require_user(request)
    data   = await request.json()
    reason = (data.get("reason") or "").strip()
    result = reject_user(user_id, admin, reason)
    if not result["ok"]:
        raise HTTPException(status_code=403, detail=result["error"])
    try:
        send_rejection_email(result["email"], result["name"], "", reason)
    except Exception as e:
        logger.warning(f"Rejection email failed: {e}")
    return {"ok": True}


@router.delete("/users/{user_id}")
async def api_delete_user(user_id: int, request: Request):
    admin  = require_user(request)
    result = delete_user(user_id, admin)
    if not result["ok"]:
        raise HTTPException(status_code=403, detail=result["error"])
    return {"ok": True}


@router.post("/users/{user_id}/restore")
async def api_restore_user(user_id: int, request: Request):
    admin     = require_user(request)
    data      = await request.json()
    new_email = (data.get("email") or "").strip()
    result    = restore_user(user_id, new_email, admin)
    if not result["ok"]:
        raise HTTPException(status_code=403, detail=result["error"])
    return {"ok": True, "user_id": user_id, "email": new_email}


@router.get("/companies")
async def api_companies(request: Request):
    user = require_user(request)
    if user["role"] != "super_admin":
        raise HTTPException(status_code=403, detail="Super admin only")
    return {"companies": get_all_companies()}


# ── Profile ───────────────────────────────────────────────────────────────────

@router.post("/profile/name")
async def api_update_name(request: Request):
    user = require_user(request)
    data = await request.json()
    name = (data.get("name") or "").strip()
    if not name:
        raise HTTPException(status_code=400, detail="Name required")
    result = update_profile_name(user["id"], name)
    if not result["ok"]:
        raise HTTPException(status_code=400, detail=result["error"])
    return {"ok": True}


@router.post("/profile/email")
async def api_update_email(request: Request):
    user = require_user(request)
    data = await request.json()
    result = change_email(user["id"], (data.get("email") or "").strip(),
                           data.get("password") or "")
    if not result["ok"]:
        raise HTTPException(status_code=400, detail=result["error"])
    return {"ok": True}


@router.post("/profile/password")
async def api_profile_password(request: Request):
    user   = require_user(request)
    data   = await request.json()
    result = change_password(user["id"], data.get("old_password", ""), data.get("new_password", ""))
    if not result["ok"]:
        raise HTTPException(status_code=400, detail=result["error"])
    return {"ok": True}
