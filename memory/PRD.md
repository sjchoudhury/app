# FinRecon — Product Requirements Document
_Updated: Jan 2026_

## Problem Statement
"Make FinRecon better and best so I can sell subscriptions." FinRecon is an existing
reconciliation system with 3 modules (Bank, GSTR-2B, Payment Gateway) built for Indian
CA firms and finance teams. The user wanted it turned into a premium SaaS that can be
sold as a subscription, with professional polish and smarter reconciliation logic.

## Architecture
- **Backend**: FastAPI (Python 3.11) wrapping the existing FinRecon standalone server
  (`server_standalone.py`). New `server.py` imports the app, initialises SQLite DB,
  adds Stripe subscription endpoints.
- **Database**: SQLite (`/app/backend/recon_data.db`) with existing tables
  (users, companies, bank_recon_runs, payment_recon_runs, audit_trail, clients, …)
  plus **new tables** for `subscriptions` and `payment_transactions`.
- **Frontend**: React 19 + React Router 7 + Tailwind + shadcn primitives. Served from
  `/app/frontend` on port 3000 with external URL via `REACT_APP_BACKEND_URL`.
- **Payments**: Stripe Checkout via `emergentintegrations` SDK (test key
  `sk_test_emergent` in backend `.env`).
- **AI**: Claude Sonnet 4 via Emergent LLM key (`ai_classifier.py`) for CFO narratives
  and transaction categorisation. Non-fatal — degrades gracefully if LLM unavailable.

## User Personas
1. **CA-firm partner** (primary buyer) — needs to manage 20-500 client reconciliations,
   wants audit-grade trail, bulk processing, unlimited seats.
2. **Finance controller / CFO** (secondary buyer) — 1-3 companies, wants AI insights,
   GSTR-2B risk scoring, month-end speed.
3. **Finance executive** (daily user) — uploads files, resolves exceptions, downloads
   auditor-ready Excel reports.

## Core Requirements (static)
- 3 reconciliation engines: Bank, GSTR-2B / IMS, Payment Gateway (Stripe, PhonePe,
  Cashfree, Zoho Payments, Razorpay).
- 14-day free Professional trial on signup, no credit card required.
- Subscription tiers: Starter ₹1,499/mo · Professional ₹3,999/mo · CA Firm ₹9,999/mo
  (annual = 2 months free).
- Role-based access: super_admin, company_admin, user, viewer.
- Immutable audit trail (SHA-256 input fingerprint, user, timestamp).

## What's Been Implemented (Jan 2026)

### Backend (new in this session)
- [x] `server.py` entry point wrapping existing app, 122+ routes
- [x] `/api/subscription/plans` public plan catalogue
- [x] `/api/subscription/me` returns trialing / active subscription
- [x] `/api/subscription/checkout` creates Stripe session (server-defined amounts)
- [x] `/api/subscription/status/{id}` polls Stripe (returns processing for pending)
- [x] `/api/subscription/history` billing history
- [x] `/api/subscription/cancel` cancel at period end
- [x] `/api/webhook/stripe` webhook handler
- [x] `/api/version` version endpoint
- [x] Auto-approved company_admin registration with auto-login + 14-day trial
- [x] Login endpoint returns Bearer token in body (for React frontend)
- [x] `payment_transactions` + `subscriptions` tables auto-created on startup
- [x] AI classifier migrated to `emergentintegrations` (Emergent LLM key)

### Frontend (new in this session)
- [x] Premium marketing landing page (hero, proof strip, 3 module cards, why-grid,
      ROI strip, 2 testimonials, CTA)
- [x] Pricing page with 3 plans, monthly/annual toggle, FAQ, enterprise CTA
- [x] Login + Signup with split emerald/cream AuthScaffold
- [x] Dashboard with KPI cards, module cards, recent runs, trial banner
- [x] Bank Reconciliation module page: 2-file upload, results table with status
      chips, filters, CFO narrative display, Excel download
- [x] GST / IMS Reconciliation module page: 2-file upload + invoice-level results
- [x] Payment Gateway Reconciliation module page: multi-file ERP + Gateway upload,
      gateway-vs-books comparison, invoice matching results
- [x] Billing page: current plan hero, 3-plan upgrade grid, monthly/annual toggle,
      billing history table
- [x] Billing Success page with Stripe session polling
- [x] History page with tabs (Bank / GST / Payment)
- [x] Team management page with invite modal
- [x] Profile page (name / email / password change)
- [x] AppShell with sidebar, user card, logout
- [x] Design system (`index.css`) — Ledger Cream + Deep Emerald + IBM Plex Mono

## Testing Status
- Backend: 18/19 passed (94.7%) — only "minor" was Stripe 502 for pending sessions,
  now fixed to return `processing` status.
- Frontend: 100% of critical flows verified by testing agent.

## Seeded Accounts
| Role | Email | Password |
|------|-------|----------|
| Super Admin | admin@finrecon.in | FinReconSuper#2026 |
| Demo CA (14-day trial) | demo@finrecon.in | Demo@Pass2026 |

## Future / Backlog
- P0: Gap diagnosis UI page (backend endpoint exists)
- P0: Audit trail viewer in Admin
- P1: Client management (CA firm multi-client) UI
- P1: TDS / 26AS reconciliation UI (backend exists)
- P1: Bulk reconciliation ZIP upload UI (backend exists)
- P1: Email notifications (currently requires `email_config.json`)
- P2: In-app notifications / onboarding tour
- P2: Stripe customer portal
- P2: Team role hierarchy and invite-by-email
- P2: Usage analytics (reconciliations this month, quota bar)

## Next Action Items
1. Optional UX polish: in-dashboard tour for first-run users
2. Optional: on-prem license activation flow page (backend `/api/license/activate` exists)
3. Enable email (Gmail App Password or SendGrid) for account approval notifications
