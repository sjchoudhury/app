"""
FinRecon — Premium SaaS entry point.

Wraps the existing FinRecon FastAPI app (3 reconciliation modules +
multi-tenant auth) and adds:
  • Stripe subscription checkout with tiered plans
  • Subscription status tracking per company
  • React-first routing (all UI served from port 3000)
"""
import os
import json
import logging
from pathlib import Path
from datetime import datetime, timezone, timedelta
from typing import Dict

from dotenv import load_dotenv
ROOT_DIR = Path(__file__).parent
load_dotenv(ROOT_DIR / ".env")

# ── Import the existing FinRecon app (all 3 recon modules + auth) ─────────────
from server_standalone import app, _require_user               # noqa: E402
from recon_db import _conn, init_db                            # noqa: E402

from fastapi import APIRouter, Request, HTTPException          # noqa: E402
from fastapi.responses import JSONResponse                     # noqa: E402

logger = logging.getLogger("finrecon.saas")
logging.basicConfig(level=logging.INFO)

init_db()

# ── Subscription tables ──────────────────────────────────────────────────────
SUB_SCHEMA = """
CREATE TABLE IF NOT EXISTS subscriptions (
    id              INTEGER PRIMARY KEY AUTOINCREMENT,
    company_id      INTEGER NOT NULL UNIQUE REFERENCES companies(id) ON DELETE CASCADE,
    plan_id         TEXT    NOT NULL DEFAULT 'trial',
    status          TEXT    NOT NULL DEFAULT 'trialing',
    cycle           TEXT    NOT NULL DEFAULT 'monthly',
    started_at      TEXT    NOT NULL DEFAULT (datetime('now')),
    current_period_end TEXT,
    last_session_id TEXT,
    last_amount     REAL    DEFAULT 0,
    last_currency   TEXT    DEFAULT 'inr'
);

CREATE TABLE IF NOT EXISTS payment_transactions (
    id              INTEGER PRIMARY KEY AUTOINCREMENT,
    session_id      TEXT    NOT NULL UNIQUE,
    company_id      INTEGER REFERENCES companies(id),
    user_id         INTEGER REFERENCES users(id),
    user_email      TEXT,
    plan_id         TEXT    NOT NULL,
    cycle           TEXT    NOT NULL,
    amount          REAL    NOT NULL,
    currency        TEXT    NOT NULL DEFAULT 'inr',
    status          TEXT    NOT NULL DEFAULT 'initiated',
    payment_status  TEXT    NOT NULL DEFAULT 'unpaid',
    metadata        TEXT    NOT NULL DEFAULT '{}',
    created_at      TEXT    NOT NULL DEFAULT (datetime('now')),
    updated_at      TEXT    NOT NULL DEFAULT (datetime('now'))
);

CREATE INDEX IF NOT EXISTS idx_subs_company ON subscriptions(company_id);
CREATE INDEX IF NOT EXISTS idx_txn_company  ON payment_transactions(company_id);
CREATE INDEX IF NOT EXISTS idx_txn_status   ON payment_transactions(status);
"""

with _conn() as _c:
    _c.executescript(SUB_SCHEMA)

# ── Pricing catalogue (server-defined; never trust the client) ───────────────
PLANS: Dict[str, Dict] = {
    "starter": {
        "id": "starter",
        "name": "Starter",
        "tagline": "For solo CAs & small finance teams",
        "monthly": 1499.00,
        "annual":  14990.00,
        "currency": "inr",
        "limits": {
            "modules": ["bank"],
            "companies": 1,
            "reconciliations_per_month": 50,
            "team_seats": 2,
            "ai_insights": False,
            "bulk_upload": False,
            "priority_support": False,
        },
        "features": [
            "Bank Reconciliation module",
            "1 company workspace",
            "50 reconciliations / month",
            "2 team members",
            "Excel report downloads",
            "Email support",
        ],
    },
    "professional": {
        "id": "professional",
        "name": "Professional",
        "tagline": "For growing finance teams",
        "monthly": 3999.00,
        "annual":  39990.00,
        "currency": "inr",
        "limits": {
            "modules": ["bank", "gst", "payment"],
            "companies": 3,
            "reconciliations_per_month": 500,
            "team_seats": 10,
            "ai_insights": True,
            "bulk_upload": False,
            "priority_support": False,
        },
        "features": [
            "All 3 modules: Bank + GST-2B + Payment Gateway",
            "3 company workspaces",
            "500 reconciliations / month",
            "10 team members",
            "AI CFO insights + smart categorisation",
            "Vendor risk scoring & trends",
            "Audit trail exports",
            "Priority email support",
        ],
        "popular": True,
    },
    "ca_firm": {
        "id": "ca_firm",
        "name": "CA Firm",
        "tagline": "For firms managing many clients",
        "monthly": 9999.00,
        "annual":  99990.00,
        "currency": "inr",
        "limits": {
            "modules": ["bank", "gst", "payment", "tds"],
            "companies": 999,
            "reconciliations_per_month": 999999,
            "team_seats": 999,
            "ai_insights": True,
            "bulk_upload": True,
            "priority_support": True,
        },
        "features": [
            "Everything in Professional, plus:",
            "Unlimited clients & companies",
            "Unlimited reconciliations",
            "Bulk reconciliation (multi-client ZIP)",
            "TDS / 26AS reconciliation",
            "White-label PDF reports",
            "Dedicated success manager",
            "Phone + priority support",
        ],
    },
}


def _plan_amount(plan_id: str, cycle: str) -> float:
    plan = PLANS.get(plan_id)
    if not plan:
        raise HTTPException(status_code=400, detail=f"Unknown plan: {plan_id}")
    if cycle not in ("monthly", "annual"):
        raise HTTPException(status_code=400, detail="cycle must be monthly or annual")
    return float(plan[cycle])


def _get_subscription(company_id: int) -> Dict:
    with _conn() as con:
        row = con.execute(
            "SELECT * FROM subscriptions WHERE company_id=?", (company_id,)
        ).fetchone()
    if row:
        return dict(row)
    trial_end = (datetime.now(timezone.utc).replace(microsecond=0)
                 + timedelta(days=14)).isoformat()
    with _conn() as con:
        con.execute(
            "INSERT INTO subscriptions (company_id, plan_id, status, cycle, current_period_end)"
            " VALUES (?, 'professional', 'trialing', 'monthly', ?)",
            (company_id, trial_end),
        )
        row = con.execute(
            "SELECT * FROM subscriptions WHERE company_id=?", (company_id,)
        ).fetchone()
    return dict(row) if row else {}


def _subscription_view(company_id: int) -> Dict:
    sub = _get_subscription(company_id)
    plan = PLANS.get(sub.get("plan_id", "professional"), PLANS["professional"])
    trialing = sub.get("status") == "trialing"
    active   = sub.get("status") in ("trialing", "active")
    effective_plan_id = "professional" if trialing else sub["plan_id"]
    effective_plan    = PLANS.get(effective_plan_id, PLANS["professional"])
    return {
        "company_id": company_id,
        "plan_id":    sub["plan_id"],
        "status":     sub["status"],
        "cycle":      sub["cycle"],
        "trialing":   trialing,
        "active":     active,
        "current_period_end": sub.get("current_period_end"),
        "effective_plan": {
            "id":     effective_plan["id"],
            "name":   effective_plan["name"],
            "limits": effective_plan["limits"],
        },
        "plan_name": plan["name"],
    }


STRIPE_API_KEY = os.environ.get("STRIPE_API_KEY", "sk_test_emergent")

sub_router = APIRouter(prefix="/api/subscription")


@sub_router.get("/plans")
async def list_plans():
    return {"plans": list(PLANS.values())}


@sub_router.get("/me")
async def my_subscription(request: Request):
    user = _require_user(request)
    cid = user.get("company_id")
    if not cid:
        raise HTTPException(400, "No company workspace for this user")
    return _subscription_view(cid)


@sub_router.post("/checkout")
async def create_checkout(request: Request):
    user = _require_user(request)
    cid  = user.get("company_id")
    if not cid:
        raise HTTPException(400, "No company workspace")

    body = await request.json()
    plan_id = body.get("plan_id")
    cycle   = body.get("cycle", "monthly")
    origin  = (body.get("origin_url") or "").rstrip("/") or str(request.base_url).rstrip("/")

    if plan_id not in PLANS:
        raise HTTPException(400, f"Invalid plan: {plan_id}")

    amount   = _plan_amount(plan_id, cycle)
    plan     = PLANS[plan_id]
    currency = plan["currency"]

    try:
        from emergentintegrations.payments.stripe.checkout import (
            StripeCheckout, CheckoutSessionRequest,
        )
    except Exception as e:
        raise HTTPException(500, f"Payments SDK unavailable: {e}")

    webhook_url = f"{origin}/api/webhook/stripe"
    stripe = StripeCheckout(api_key=STRIPE_API_KEY, webhook_url=webhook_url)

    success_url = f"{origin}/billing/success?session_id={{CHECKOUT_SESSION_ID}}"
    cancel_url  = f"{origin}/pricing?status=cancelled"

    metadata = {
        "company_id": str(cid),
        "user_id":    str(user["id"]),
        "email":      user["email"],
        "plan_id":    plan_id,
        "cycle":      cycle,
    }

    req = CheckoutSessionRequest(
        amount=amount,
        currency=currency,
        success_url=success_url,
        cancel_url=cancel_url,
        metadata=metadata,
    )
    try:
        session = await stripe.create_checkout_session(req)
    except Exception as e:
        logger.exception("Stripe session creation failed")
        raise HTTPException(502, f"Stripe error: {e}")

    with _conn() as con:
        con.execute(
            "INSERT INTO payment_transactions "
            "(session_id, company_id, user_id, user_email, plan_id, cycle, amount, currency, status, metadata)"
            " VALUES (?,?,?,?,?,?,?,?,?,?)",
            (session.session_id, cid, user["id"], user["email"],
             plan_id, cycle, amount, currency, "initiated",
             json.dumps(metadata))
        )

    return {"url": session.url, "session_id": session.session_id}


@sub_router.get("/status/{session_id}")
async def check_checkout_status(session_id: str, request: Request):
    _require_user(request)

    with _conn() as con:
        txn = con.execute(
            "SELECT * FROM payment_transactions WHERE session_id=?", (session_id,)
        ).fetchone()
    if not txn:
        raise HTTPException(404, "Session not found")
    txn = dict(txn)

    if txn["status"] == "paid":
        return {
            "status": "paid",
            "payment_status": txn["payment_status"],
            "plan_id": txn["plan_id"],
            "cycle":   txn["cycle"],
            "amount":  txn["amount"],
            "currency": txn["currency"],
        }

    try:
        from emergentintegrations.payments.stripe.checkout import StripeCheckout
        stripe = StripeCheckout(
            api_key=STRIPE_API_KEY,
            webhook_url=f"{str(request.base_url).rstrip('/')}/api/webhook/stripe",
        )
        status = await stripe.get_checkout_status(session_id)
    except Exception as e:
        # Stripe can return 502-like errors while a session is still open
        # (not expired, not paid). Return processing so the frontend keeps polling.
        logger.info(f"Stripe status check pending: {e}")
        return {
            "status": "processing",
            "payment_status": "unpaid",
            "plan_id": txn["plan_id"],
            "cycle":   txn["cycle"],
            "amount":  txn["amount"],
            "currency": txn["currency"],
        }

    paid     = (status.payment_status == "paid")
    expired  = (status.status == "expired")
    new_status = "paid" if paid else ("expired" if expired else "initiated")

    with _conn() as con:
        con.execute(
            "UPDATE payment_transactions "
            "SET status=?, payment_status=?, updated_at=datetime('now') "
            "WHERE session_id=? AND status <> 'paid'",
            (new_status, status.payment_status, session_id)
        )
        if paid and txn["status"] != "paid":
            days = 365 if txn["cycle"] == "annual" else 30
            period_end = (datetime.now(timezone.utc)
                          + timedelta(days=days)).replace(microsecond=0).isoformat()
            con.execute(
                "INSERT OR IGNORE INTO subscriptions (company_id, plan_id) VALUES (?, ?)",
                (txn["company_id"], txn["plan_id"])
            )
            con.execute(
                "UPDATE subscriptions "
                "SET plan_id=?, status='active', cycle=?, current_period_end=?, "
                "    last_session_id=?, last_amount=?, last_currency=? "
                "WHERE company_id=?",
                (txn["plan_id"], txn["cycle"], period_end,
                 session_id, txn["amount"], txn["currency"], txn["company_id"])
            )

    return {
        "status": "paid" if paid else ("expired" if expired else "processing"),
        "payment_status": status.payment_status,
        "plan_id": txn["plan_id"],
        "cycle":   txn["cycle"],
        "amount":  txn["amount"],
        "currency": txn["currency"],
    }


@sub_router.post("/cancel")
async def cancel_subscription(request: Request):
    user = _require_user(request)
    if user.get("role") not in ("super_admin", "company_admin"):
        raise HTTPException(403, "Only company admins can cancel subscriptions")
    cid = user["company_id"]
    with _conn() as con:
        con.execute(
            "UPDATE subscriptions SET status='cancelled' WHERE company_id=?", (cid,)
        )
    return {"ok": True, "subscription": _subscription_view(cid)}


@sub_router.get("/history")
async def billing_history(request: Request):
    user = _require_user(request)
    with _conn() as con:
        rows = con.execute(
            "SELECT session_id, plan_id, cycle, amount, currency, status, payment_status, created_at "
            "FROM payment_transactions WHERE company_id=? ORDER BY created_at DESC LIMIT 50",
            (user["company_id"],)
        ).fetchall()
    return {"history": [dict(r) for r in rows]}


@app.post("/api/webhook/stripe")
async def stripe_webhook(request: Request):
    try:
        from emergentintegrations.payments.stripe.checkout import StripeCheckout
        stripe = StripeCheckout(
            api_key=STRIPE_API_KEY,
            webhook_url=f"{str(request.base_url).rstrip('/')}/api/webhook/stripe",
        )
        body = await request.body()
        sig  = request.headers.get("Stripe-Signature", "")
        event = await stripe.handle_webhook(body, sig)
        if event.event_type == "checkout.session.completed":
            with _conn() as con:
                con.execute(
                    "UPDATE payment_transactions SET status='paid', payment_status=? WHERE session_id=?",
                    (event.payment_status or "paid", event.session_id)
                )
        return {"ok": True}
    except Exception as e:
        logger.warning(f"Webhook error: {e}")
        return JSONResponse({"ok": False, "error": str(e)}, status_code=200)


app.include_router(sub_router)


@app.get("/api/version")
async def version():
    return {
        "name": "FinRecon",
        "version": "3.0 (SaaS)",
        "modules": ["bank", "gst", "payment", "tds"],
        "build": datetime.now().strftime("%Y%m%d"),
    }


logger.info("FinRecon SaaS server loaded with %d routes", len(app.routes))
