"""
recon_db.py — Central SQLite database for the Reconciliation System.
Final version — schema matches existing recon_data.db exactly.
"""

import sqlite3
import hashlib
import secrets
import json
import logging
from datetime import datetime, timedelta
from pathlib import Path
from typing import Optional, Dict, List

logger = logging.getLogger(__name__)

DB_PATH = Path(__file__).parent / "recon_data.db"
SESSION_TTL_HOURS  = 12   # absolute max lifetime of a session
SESSION_IDLE_MINS  = 30   # idle timeout — session expires if no activity for 30 min


def _conn() -> sqlite3.Connection:
    con = sqlite3.connect(str(DB_PATH))
    con.row_factory = sqlite3.Row
    con.execute("PRAGMA journal_mode=WAL")
    con.execute("PRAGMA foreign_keys=ON")
    return con


SCHEMA = """
CREATE TABLE IF NOT EXISTS companies (
    id           INTEGER PRIMARY KEY AUTOINCREMENT,
    name         TEXT    NOT NULL UNIQUE,
    gstin        TEXT,
    plan         TEXT    NOT NULL DEFAULT 'free',
    is_active    INTEGER NOT NULL DEFAULT 1,
    created_at   TEXT    NOT NULL DEFAULT (datetime('now')),
    created_by   INTEGER
);

CREATE TABLE IF NOT EXISTS users (
    id            INTEGER PRIMARY KEY AUTOINCREMENT,
    name          TEXT    NOT NULL,
    email         TEXT    NOT NULL UNIQUE COLLATE NOCASE,
    password_hash TEXT    NOT NULL,
    role          TEXT    NOT NULL DEFAULT 'user',
    company_id    INTEGER REFERENCES companies(id) ON DELETE CASCADE,
    is_active     INTEGER NOT NULL DEFAULT 1,
    approved      INTEGER NOT NULL DEFAULT 0,
    created_at    TEXT    NOT NULL DEFAULT (datetime('now')),
    last_login    TEXT,
    invited_by    INTEGER REFERENCES users(id),
    deleted_at    TEXT,
    deleted_by    INTEGER REFERENCES users(id)
);

CREATE TABLE IF NOT EXISTS sessions (
    token          TEXT    PRIMARY KEY,
    user_id        INTEGER NOT NULL REFERENCES users(id) ON DELETE CASCADE,
    created_at     TEXT    NOT NULL DEFAULT (datetime('now')),
    expires_at     TEXT    NOT NULL,
    idle_expires_at TEXT   NOT NULL,
    ip_address     TEXT,
    device_hint    TEXT
);

CREATE TABLE IF NOT EXISTS error_log (
    id          INTEGER PRIMARY KEY AUTOINCREMENT,
    occurred_at TEXT    NOT NULL DEFAULT (datetime('now')),
    module      TEXT    NOT NULL,
    user_id     INTEGER REFERENCES users(id),
    user_email  TEXT,
    company     TEXT,
    error_type  TEXT,
    error_msg   TEXT,
    traceback   TEXT
);

CREATE TABLE IF NOT EXISTS bank_recon_runs (
    id                  INTEGER PRIMARY KEY AUTOINCREMENT,
    run_id              TEXT    NOT NULL UNIQUE,
    company_id          INTEGER REFERENCES companies(id),
    company             TEXT    NOT NULL,
    period              TEXT    NOT NULL,
    period_from         TEXT,
    period_to           TEXT,
    run_date            TEXT    NOT NULL DEFAULT (datetime('now')),
    run_by_user_id      INTEGER REFERENCES users(id),
    run_by_name         TEXT,
    bank_filename       TEXT,
    erp_filename        TEXT,
    total_bank_txns     INTEGER DEFAULT 0,
    total_erp_txns      INTEGER DEFAULT 0,
    matched_count       INTEGER DEFAULT 0,
    needs_review_count  INTEGER DEFAULT 0,
    unmatched_bank      INTEGER DEFAULT 0,
    unmatched_erp       INTEGER DEFAULT 0,
    activmoney_count    INTEGER DEFAULT 0,
    match_rate          REAL    DEFAULT 0,
    bank_total_deposits     REAL DEFAULT 0,
    bank_total_withdrawals  REAL DEFAULT 0,
    erp_total_deposits      REAL DEFAULT 0,
    erp_total_withdrawals   REAL DEFAULT 0,
    deposit_diff            REAL DEFAULT 0,
    withdrawal_diff         REAL DEFAULT 0,
    opening_balance     REAL DEFAULT 0,
    closing_balance     REAL DEFAULT 0,
    summary_json        TEXT,
    status              TEXT DEFAULT 'completed'
);

CREATE TABLE IF NOT EXISTS bank_closing_balances (
    id          INTEGER PRIMARY KEY AUTOINCREMENT,
    company_id  INTEGER REFERENCES companies(id),
    company     TEXT NOT NULL,
    period      TEXT NOT NULL,
    period_to   TEXT NOT NULL,
    balance     REAL NOT NULL DEFAULT 0,
    run_id      TEXT NOT NULL,
    set_at      TEXT NOT NULL DEFAULT (datetime('now')),
    UNIQUE(company_id, period)
);

CREATE TABLE IF NOT EXISTS payment_recon_runs (
    id              INTEGER PRIMARY KEY AUTOINCREMENT,
    run_id          TEXT NOT NULL UNIQUE,
    company_id      INTEGER REFERENCES companies(id),
    company         TEXT NOT NULL,
    period          TEXT NOT NULL,
    run_date        TEXT NOT NULL DEFAULT (datetime('now')),
    run_by_user_id  INTEGER REFERENCES users(id),
    run_by_name     TEXT,
    total_invoices          INTEGER DEFAULT 0,
    matched_invoices        INTEGER DEFAULT 0,
    outstanding_invoices    INTEGER DEFAULT 0,
    total_collected_inr     REAL    DEFAULT 0,
    total_outstanding_inr   REAL    DEFAULT 0,
    gateway_gap_inr         REAL    DEFAULT 0,
    gateway_totals_json     TEXT,
    probable_matches_count  INTEGER DEFAULT 0,
    summary_json            TEXT,
    status                  TEXT    DEFAULT 'completed'
);

CREATE TABLE IF NOT EXISTS payment_recon_gateway_summary (
    id              INTEGER PRIMARY KEY AUTOINCREMENT,
    run_id          TEXT NOT NULL REFERENCES payment_recon_runs(run_id) ON DELETE CASCADE,
    gateway         TEXT NOT NULL,
    gateway_total   REAL DEFAULT 0,
    zoho_total      REAL DEFAULT 0,
    difference      REAL DEFAULT 0,
    missing_in_zoho INTEGER DEFAULT 0,
    missing_in_gw   INTEGER DEFAULT 0
);

CREATE TABLE IF NOT EXISTS payment_exceptions (
    id                 INTEGER PRIMARY KEY AUTOINCREMENT,
    exception_id       TEXT    NOT NULL UNIQUE,
    company_id         INTEGER REFERENCES companies(id),
    company            TEXT    NOT NULL,
    gateway            TEXT    NOT NULL,
    remark             TEXT    NOT NULL,
    currency           TEXT    NOT NULL DEFAULT 'INR',
    amount_fc          REAL    DEFAULT 0,
    amount_inr         REAL    DEFAULT 0,
    customer           TEXT    DEFAULT '',
    invoice_no         TEXT    DEFAULT '',
    txn_date           TEXT    DEFAULT '',
    first_seen_period  TEXT    NOT NULL,
    last_seen_period   TEXT    NOT NULL,
    first_seen_run_id  TEXT    NOT NULL,
    last_seen_run_id   TEXT    NOT NULL,
    months_pending     INTEGER NOT NULL DEFAULT 1,
    status             TEXT    NOT NULL DEFAULT 'open',
    resolved_period    TEXT    DEFAULT '',
    resolved_run_id    TEXT    DEFAULT '',
    detail_json        TEXT    NOT NULL DEFAULT '{}'
);

CREATE TABLE IF NOT EXISTS clients (
    id              INTEGER PRIMARY KEY AUTOINCREMENT,
    company_id      INTEGER NOT NULL REFERENCES companies(id) ON DELETE CASCADE,
    name            TEXT    NOT NULL,
    gstin           TEXT    NOT NULL DEFAULT '',
    pan             TEXT    NOT NULL DEFAULT '',
    contact_name    TEXT    NOT NULL DEFAULT '',
    contact_email   TEXT    NOT NULL DEFAULT '',
    industry        TEXT    NOT NULL DEFAULT '',
    notes           TEXT    NOT NULL DEFAULT '',
    is_active       INTEGER NOT NULL DEFAULT 1,
    created_at      TEXT    NOT NULL DEFAULT (datetime('now')),
    created_by      INTEGER REFERENCES users(id)
);

CREATE TABLE IF NOT EXISTS audit_trail (
    id                  INTEGER PRIMARY KEY AUTOINCREMENT,
    event_at            TEXT    NOT NULL DEFAULT (datetime('now')),
    module              TEXT    NOT NULL,           -- 'bank' | 'gst' | 'payment' | 'tds'
    run_id              TEXT    NOT NULL,
    company             TEXT    NOT NULL,
    period              TEXT    NOT NULL,
    user_id             INTEGER REFERENCES users(id),
    user_email          TEXT    NOT NULL DEFAULT '',
    user_name           TEXT    NOT NULL DEFAULT '',
    ip_address          TEXT    NOT NULL DEFAULT '',
    input_file_count    INTEGER NOT NULL DEFAULT 0,
    input_fingerprints  TEXT    NOT NULL DEFAULT '{}',  -- JSON: {filename: sha256}
    hash_of_inputs      TEXT    NOT NULL DEFAULT '',    -- SHA256 of concatenated fingerprints
    action              TEXT    NOT NULL DEFAULT 'run_completed',
    notes               TEXT    NOT NULL DEFAULT ''
);

CREATE INDEX IF NOT EXISTS idx_users_email        ON users(email);
CREATE INDEX IF NOT EXISTS idx_users_company      ON users(company_id);
CREATE INDEX IF NOT EXISTS idx_sessions_token     ON sessions(token);
CREATE INDEX IF NOT EXISTS idx_bank_company       ON bank_recon_runs(company_id);
CREATE INDEX IF NOT EXISTS idx_payment_company    ON payment_recon_runs(company_id);
CREATE INDEX IF NOT EXISTS idx_closing_co         ON bank_closing_balances(company_id, period);
CREATE INDEX IF NOT EXISTS idx_exceptions_company ON payment_exceptions(company_id, status);
CREATE INDEX IF NOT EXISTS idx_exceptions_gateway ON payment_exceptions(gateway, status);
CREATE INDEX IF NOT EXISTS idx_clients_company    ON clients(company_id);
CREATE INDEX IF NOT EXISTS idx_audit_run          ON audit_trail(run_id);
CREATE INDEX IF NOT EXISTS idx_audit_company      ON audit_trail(company, period);
CREATE INDEX IF NOT EXISTS idx_audit_user         ON audit_trail(user_id);
"""


def init_db():
    with _conn() as con:
        con.executescript(SCHEMA)
        # ── Live migrations (add columns if upgrading from older schema) ──────
        _migrate(con)
        # ── Seed super admin ──────────────────────────────────────────────────
        if con.execute("SELECT COUNT(*) FROM users WHERE role='super_admin'").fetchone()[0] == 0:
            import os
            sa_password = os.environ.get('FINRECON_SUPER_KEY', '').strip()
            if not sa_password:
                sa_password = secrets.token_urlsafe(16)
                print(f"\n{'='*60}")
                print(f"  FinRecon — Super Admin Created")
                print(f"  Email   : admin@finrecon.in")
                print(f"  Password: {sa_password}")
                print(f"  Save this — it will NOT be shown again.")
                print(f"{'='*60}\n")
            con.execute(
                "INSERT INTO users (name,email,password_hash,role,is_active,approved)"
                " VALUES (?,?,?,?,1,1)",
                ("Super Admin", "admin@finrecon.in",
                 _hash_password(sa_password), "super_admin")
            )
            logger.info("Super admin created")


def _migrate(con: sqlite3.Connection):
    """Add columns that exist in the new schema but may be missing in an existing DB."""
    existing = {row[1] for row in con.execute("PRAGMA table_info(users)").fetchall()}
    if 'deleted_at'  not in existing:
        con.execute("ALTER TABLE users ADD COLUMN deleted_at TEXT")
    if 'deleted_by'  not in existing:
        con.execute("ALTER TABLE users ADD COLUMN deleted_by INTEGER")
    # approved column: old schema had default 1, new default is 0 — existing rows are fine
    if 'approved' not in existing:
        con.execute("ALTER TABLE users ADD COLUMN approved INTEGER NOT NULL DEFAULT 0")

    sess_cols = {row[1] for row in con.execute("PRAGMA table_info(sessions)").fetchall()}
    if 'device_hint' not in sess_cols:
        con.execute("ALTER TABLE sessions ADD COLUMN device_hint TEXT")
    if 'idle_expires_at' not in sess_cols:
        # Back-fill: set idle_expires_at = expires_at for existing sessions
        con.execute("ALTER TABLE sessions ADD COLUMN idle_expires_at TEXT NOT NULL DEFAULT ''")
        con.execute("UPDATE sessions SET idle_expires_at = expires_at WHERE idle_expires_at = ''")

    # ── Add client_id to run tables (multi-client support) ───────────────
    bank_cols = {row[1] for row in con.execute("PRAGMA table_info(bank_recon_runs)").fetchall()}
    if 'client_id' not in bank_cols:
        con.execute("ALTER TABLE bank_recon_runs ADD COLUMN client_id INTEGER REFERENCES clients(id)")
        con.execute("CREATE INDEX IF NOT EXISTS idx_bank_client ON bank_recon_runs(client_id)")
    if 'run_number' not in bank_cols:
        con.execute("ALTER TABLE bank_recon_runs ADD COLUMN run_number INTEGER NOT NULL DEFAULT 1")

    pay_cols = {row[1] for row in con.execute("PRAGMA table_info(payment_recon_runs)").fetchall()}
    if 'client_id' not in pay_cols:
        con.execute("ALTER TABLE payment_recon_runs ADD COLUMN client_id INTEGER REFERENCES clients(id)")
        con.execute("CREATE INDEX IF NOT EXISTS idx_payment_client ON payment_recon_runs(client_id)")

    bal_cols = {row[1] for row in con.execute("PRAGMA table_info(bank_closing_balances)").fetchall()}
    if 'client_id' not in bal_cols:
        con.execute("ALTER TABLE bank_closing_balances ADD COLUMN client_id INTEGER REFERENCES clients(id)")

    # error_log is created fresh — no migration needed, CREATE IF NOT EXISTS handles it

    # ── audit_trail — added in v1.4 ──────────────────────────────────────────────────
    audit_cols = {row[1] for row in con.execute("PRAGMA table_info(audit_trail)").fetchall()}
    if audit_cols and 'ip_address' not in audit_cols:
        con.execute("ALTER TABLE audit_trail ADD COLUMN ip_address TEXT NOT NULL DEFAULT ''")
    if audit_cols and 'notes' not in audit_cols:
        con.execute("ALTER TABLE audit_trail ADD COLUMN notes TEXT NOT NULL DEFAULT ''")


# ── Audit Trail ────────────────────────────────────────────────────────────────────

def log_audit_event(
    module: str,
    run_id: str,
    company: str,
    period: str,
    input_files: dict,
    user: dict = None,
    ip_address: str = "",
    action: str = "run_completed",
    notes: str = "",
) -> int:
    """
    Write one immutable audit-trail record.

    input_files: {filename: raw_bytes_or_sha256_hex}.
    Returns new row id.
    """
    fingerprints: dict = {}
    for fname, file_content in (input_files or {}).items():
        if isinstance(file_content, (bytes, bytearray)):
            fingerprints[fname] = hashlib.sha256(file_content).hexdigest()
        elif isinstance(file_content, str) and len(file_content) == 64:
            fingerprints[fname] = file_content
        else:
            fingerprints[fname] = hashlib.sha256(str(file_content).encode()).hexdigest()

    canonical = json.dumps(fingerprints, sort_keys=True, separators=(",", ":"))
    hash_of_inputs = hashlib.sha256(canonical.encode()).hexdigest()

    user_id    = (user or {}).get("id")
    user_email = (user or {}).get("email", "")
    user_name  = (user or {}).get("name", "")

    with _conn() as con:
        cur = con.execute(
            """
            INSERT INTO audit_trail
                (module, run_id, company, period,
                 user_id, user_email, user_name, ip_address,
                 input_file_count, input_fingerprints, hash_of_inputs,
                 action, notes)
            VALUES (?,?,?,?,?,?,?,?,?,?,?,?,?)
            """,
            (
                module, run_id, company, period,
                user_id, user_email, user_name, ip_address,
                len(fingerprints), json.dumps(fingerprints), hash_of_inputs,
                action, notes,
            ),
        )
        row_id = cur.lastrowid
    logger.info(
        f"Audit: {module} run={run_id} company={company} period={period} "
        f"by={user_email} files={len(fingerprints)} hash={hash_of_inputs[:12]}..."
    )
    return row_id


def get_audit_trail(
    company: str = None,
    module: str = None,
    run_id: str = None,
    limit: int = 100,
) -> List[Dict]:
    """Return audit trail records, newest first."""
    clauses, params = [], []
    if company:
        clauses.append("company = ?"); params.append(company)
    if module:
        clauses.append("module = ?");  params.append(module)
    if run_id:
        clauses.append("run_id = ?");  params.append(run_id)
    where = ("WHERE " + " AND ".join(clauses)) if clauses else ""
    sql = f"SELECT * FROM audit_trail {{where}} ORDER BY id DESC LIMIT ?"
    params.append(limit)
    with _conn() as con:
        return [dict(r) for r in con.execute(sql, params).fetchall()]


# ── Helpers ─────────────────────────────────────────────────────────────────────────────────

def _hash_password(p: str, salt: str = None) -> str:
    """
    PBKDF2-HMAC-SHA256, 260k iterations, random per-user salt.
    Stored format:  pbkdf2$<hex_salt>$<hex_hash>
    """
    if salt is None:
        salt = secrets.token_hex(16)
    raw = hashlib.pbkdf2_hmac(
        'sha256',
        p.encode('utf-8'),
        (salt + 'finrecon_2026').encode('utf-8'),
        260_000
    )
    return f"pbkdf2${salt}${raw.hex()}"


def _verify_password(plain: str, stored: str) -> bool:
    """Verify password — supports PBKDF2 and legacy SHA-256 (auto-upgrades on login)."""
    if stored.startswith('pbkdf2$'):
        _, salt, _ = stored.split('$', 2)
        return _hash_password(plain, salt) == stored
    # Legacy SHA-256 — will be upgraded on next successful login
    return hashlib.sha256(f"recon_salt_2026{plain}".encode()).hexdigest() == stored


def _get_or_create_company(con, name: str, created_by: int = None) -> int:
    row = con.execute("SELECT id FROM companies WHERE name=?", (name,)).fetchone()
    if row:
        return row["id"]
    return con.execute(
        "INSERT INTO companies (name, created_by) VALUES (?,?)", (name, created_by)
    ).lastrowid


# ── Auth ──────────────────────────────────────────────────────────────────────

def register(name: str, email: str, password: str, company_name: str) -> Dict:
    """Self-registration: creates company workspace + company_admin account.
    Auto-approved for SaaS signups (14-day Professional trial starts immediately)."""
    name, email, company_name = name.strip(), email.strip().lower(), company_name.strip()
    if not all([name, email, password, company_name]):
        return {"ok": False, "error": "All fields are required"}
    if len(password) < 8:
        return {"ok": False, "error": "Password must be at least 8 characters"}
    if '@' not in email:
        return {"ok": False, "error": "Invalid email address"}
    with _conn() as con:
        if con.execute("SELECT 1 FROM users WHERE email=?", (email,)).fetchone():
            return {"ok": False, "error": "Email already registered"}
        company_id = _get_or_create_company(con, company_name)
        con.execute(
            "INSERT INTO users (name,email,password_hash,role,company_id,invited_by,approved,is_active)"
            " VALUES (?,?,?,?,?,?,1,1)",
            (name, email, _hash_password(password), "company_admin", company_id, None)
        )
        return {"ok": True, "company": company_name, "pending": False}


def create_user(name: str, email: str, password: str, role: str,
                company_id: int, created_by: int) -> Dict:
    """Admin-created accounts are pre-approved (approved=1)."""
    valid_roles = {"company_admin", "viewer", "user"}
    if role not in valid_roles:
        return {"ok": False, "error": f"Role must be one of: {', '.join(sorted(valid_roles))}"}
    if len(password) < 8:
        return {"ok": False, "error": "Password must be at least 8 characters"}
    email = email.strip().lower()
    if '@' not in email:
        return {"ok": False, "error": "Invalid email address"}
    with _conn() as con:
        if con.execute("SELECT 1 FROM users WHERE email=?", (email,)).fetchone():
            return {"ok": False, "error": "Email already registered"}
        con.execute(
            "INSERT INTO users (name,email,password_hash,role,company_id,invited_by,approved)"
            " VALUES (?,?,?,?,?,?,1)",
            (name, email, _hash_password(password), role, company_id, created_by)
        )
        return {"ok": True}


def login(email: str, password: str, ip: str = "", device_hint: str = "") -> Dict:
    with _conn() as con:
        row = con.execute(
            "SELECT u.*, c.name AS company_name FROM users u"
            " LEFT JOIN companies c ON u.company_id=c.id"
            " WHERE u.email=? AND u.is_active=1 AND u.deleted_at IS NULL", (email,)
        ).fetchone()
        if not row or not _verify_password(password, row["password_hash"]):
            return {"ok": False, "error": "Invalid email or password"}
        if not row["approved"]:
            return {"ok": False, "error": "Your account is pending approval by the administrator"}

        # ── Auto-upgrade legacy SHA-256 hash to PBKDF2 ────────────────────
        if not row["password_hash"].startswith("pbkdf2$"):
            con.execute("UPDATE users SET password_hash=? WHERE id=?",
                        (_hash_password(password), row["id"]))

        # ── Enforce 1 active session per user (kick previous) ─────────────
        con.execute("DELETE FROM sessions WHERE user_id=?", (row["id"],))

        token   = secrets.token_urlsafe(32)
        expires      = (datetime.now() + timedelta(hours=SESSION_TTL_HOURS)).isoformat()
        idle_expires = (datetime.now() + timedelta(minutes=SESSION_IDLE_MINS)).isoformat()
        con.execute(
            "INSERT INTO sessions (token,user_id,expires_at,idle_expires_at,ip_address,device_hint)"
            " VALUES (?,?,?,?,?,?)",
            (token, row["id"], expires, idle_expires, ip, device_hint)
        )
        con.execute("UPDATE users SET last_login=? WHERE id=?",
                    (datetime.now().isoformat(), row["id"]))
        return {
            "ok": True, "token": token,
            "user": {
                "id":           row["id"],
                "name":         row["name"],
                "email":        row["email"],
                "role":         row["role"],
                "company_id":   row["company_id"],
                "company_name": row["company_name"] or "",
            }
        }


def verify_session(token: str) -> Optional[Dict]:
    if not token:
        return None
    with _conn() as con:
        row = con.execute(
            "SELECT u.id,u.name,u.email,u.role,u.company_id,c.name AS company_name"
            " FROM sessions s JOIN users u ON s.user_id=u.id"
            " LEFT JOIN companies c ON u.company_id=c.id"
            " WHERE s.token=?"
            "   AND s.expires_at > datetime('now')"
            "   AND s.idle_expires_at > datetime('now')"
            "   AND u.is_active=1 AND u.approved=1 AND u.deleted_at IS NULL",
            (token,)
        ).fetchone()
        if not row:
            return None
        # Bump idle expiry on every valid request (sliding window)
        new_idle = (datetime.now() + timedelta(minutes=SESSION_IDLE_MINS)).isoformat()
        con.execute(
            "UPDATE sessions SET idle_expires_at=? WHERE token=?",
            (new_idle, token)
        )
        return dict(row)


def logout(token: str):
    with _conn() as con:
        con.execute("DELETE FROM sessions WHERE token=?", (token,))


def change_password(user_id: int, old_password: str, new_password: str) -> Dict:
    if len(new_password) < 8:
        return {"ok": False, "error": "Password must be at least 8 characters"}
    with _conn() as con:
        row = con.execute("SELECT password_hash,role FROM users WHERE id=?", (user_id,)).fetchone()
        if not row or not _verify_password(old_password, row["password_hash"]):
            return {"ok": False, "error": "Current password incorrect"}
        con.execute("UPDATE users SET password_hash=? WHERE id=?",
                    (_hash_password(new_password), user_id))
        return {"ok": True}


def list_users(requesting_user: Dict) -> List[Dict]:
    base = ("SELECT u.id,u.name,u.email,u.role,u.is_active,u.created_at,u.last_login,"
            "c.name AS company_name,u.company_id,ib.name AS invited_by_name"
            " FROM users u"
            " LEFT JOIN companies c ON u.company_id=c.id"
            " LEFT JOIN users ib    ON u.invited_by=ib.id")
    role = requesting_user.get("role", "")
    with _conn() as con:
        if role == "super_admin":
            rows = con.execute(base + " ORDER BY u.company_id,u.id").fetchall()
        elif role == "company_admin":
            rows = con.execute(base + " WHERE u.company_id=? ORDER BY u.id",
                               (requesting_user["company_id"],)).fetchall()
        elif role == "sub_admin":
            rows = con.execute(base + " WHERE u.invited_by=? ORDER BY u.id",
                               (requesting_user["id"],)).fetchall()
        else:
            return []
        return [dict(r) for r in rows]


def toggle_user_active(user_id: int, requesting_user: Dict) -> Dict:
    with _conn() as con:
        target = con.execute("SELECT * FROM users WHERE id=?", (user_id,)).fetchone()
        if not target:
            return {"ok": False, "error": "User not found"}
        role = requesting_user.get("role", "")
        if role == "super_admin":
            pass
        elif role == "company_admin":
            if target["company_id"] != requesting_user["company_id"]:
                return {"ok": False, "error": "Not in your company"}
        elif role == "sub_admin":
            if target["invited_by"] != requesting_user["id"]:
                return {"ok": False, "error": "Not your user"}
        else:
            return {"ok": False, "error": "No permission"}
        new_state = 0 if target["is_active"] else 1
        con.execute("UPDATE users SET is_active=? WHERE id=?", (new_state, user_id))
        return {"ok": True, "is_active": new_state}


def get_all_companies() -> List[Dict]:
    with _conn() as con:
        rows = con.execute(
            "SELECT c.id,c.name,c.plan,c.is_active,c.created_at,"
            "COUNT(u.id) AS user_count FROM companies c"
            " LEFT JOIN users u ON u.company_id=c.id"
            " GROUP BY c.id ORDER BY c.created_at DESC"
        ).fetchall()
        return [dict(r) for r in rows]


# ── Bank Recon Logging ────────────────────────────────────────────────────────

def save_bank_run(summary: Dict, bank_filename: str = "", erp_filename: str = "",
                  user_id: int = None, user_name: str = "System",
                  company_id: int = None, client_id: int = None) -> str:
    import uuid
    run_id  = str(uuid.uuid4())[:12].upper().replace("-", "")
    company = summary.get("company", "Unknown")
    period  = summary.get("period",  "Unknown")
    with _conn() as con:
        if not company_id:
            company_id = _get_or_create_company(con, company, created_by=user_id)
        # Determine run_number: how many runs for this company+period already exist?
        existing_count = con.execute(
            "SELECT COUNT(*) FROM bank_recon_runs WHERE company_id=? AND period=?",
            (company_id, period)
        ).fetchone()[0]
        run_number = existing_count + 1
        con.execute("""
            INSERT INTO bank_recon_runs (
                run_id,company_id,company,period,period_from,period_to,
                run_by_user_id,run_by_name,bank_filename,erp_filename,
                total_bank_txns,total_erp_txns,matched_count,needs_review_count,
                unmatched_bank,unmatched_erp,activmoney_count,match_rate,
                bank_total_deposits,bank_total_withdrawals,
                erp_total_deposits,erp_total_withdrawals,
                deposit_diff,withdrawal_diff,opening_balance,closing_balance,
                summary_json,client_id,run_number
            ) VALUES (?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?)
        """, (
            run_id, company_id, company, period,
            summary.get("period_from",""), summary.get("period_to",""),
            user_id, user_name, bank_filename, erp_filename,
            summary.get("total_bank_transactions",0), summary.get("total_erp_transactions",0),
            summary.get("total_matched",0),           summary.get("total_needs_review",0),
            summary.get("unmatched_bank_count",0),    summary.get("unmatched_erp_count",0),
            summary.get("activmoney_count",0),         summary.get("match_rate",0),
            summary.get("bank_total_deposits",0),      summary.get("bank_total_withdrawals",0),
            summary.get("erp_total_deposits",0),       summary.get("erp_total_withdrawals",0),
            summary.get("deposit_diff",0),             summary.get("withdrawal_diff",0),
            summary.get("opening_balance",0),          summary.get("closing_balance",0),
            json.dumps(summary), client_id, run_number
        ))
        # Only update closing balance with the LATEST run for that period
        if summary.get("closing_balance") is not None and period != "Unknown":
            con.execute(
                "INSERT OR REPLACE INTO bank_closing_balances"
                " (company_id,company,period,period_to,balance,run_id) VALUES (?,?,?,?,?,?)",
                (company_id, company, period,
                 summary.get("period_to",""), summary.get("closing_balance",0), run_id)
            )
    logger.info(f"Bank run saved: {run_id} — {company} {period} (run #{run_number})")
    # Immutable audit trail entry for every bank reconciliation run
    log_audit_event(
        module="bank", run_id=run_id, company=company, period=period,
        input_files={bank_filename: bank_filename, erp_filename: erp_filename},
        user={"id": user_id, "email": "", "name": user_name},
        action="run_completed",
        notes=f"Bank txns={summary.get('total_bank_transactions',0)} ERP txns={summary.get('total_erp_transactions',0)} match_rate={summary.get('match_rate',0):.1f}%",
    )
    return run_id


def get_bank_opening_balance(company: str, current_period_from: str) -> Optional[float]:
    if not company or not current_period_from:
        return None
    try:
        current_start = datetime.strptime(current_period_from, "%d/%m/%Y")
    except:
        return None
    with _conn() as con:
        for row in con.execute(
            "SELECT period_to,balance FROM bank_closing_balances WHERE company=?"
            " ORDER BY period_to DESC", (company,)
        ).fetchall():
            try:
                if datetime.strptime(row["period_to"], "%d/%m/%Y") < current_start:
                    return row["balance"]
            except:
                continue
    return None


def get_bank_runs(requesting_user: Dict = None, limit: int = 24) -> List[Dict]:
    base = ("SELECT run_id,company,period,run_date,run_by_name,"
            "total_bank_txns,total_erp_txns,matched_count,"
            "match_rate,unmatched_bank,unmatched_erp,"
            "deposit_diff,closing_balance,status,run_by_user_id,company_id,"
            "COALESCE(run_number,1) AS run_number"
            " FROM bank_recon_runs")
    with _conn() as con:
        if requesting_user and requesting_user.get("role") != "super_admin":
            cid, uid, role = (requesting_user.get("company_id"),
                              requesting_user.get("id"),
                              requesting_user.get("role"))
            if role == "company_admin":
                rows = con.execute(base+" WHERE company_id=? ORDER BY run_date DESC LIMIT ?",
                                   (cid, limit)).fetchall()
            else:
                rows = con.execute(base+" WHERE run_by_user_id=? ORDER BY run_date DESC LIMIT ?",
                                   (uid, limit)).fetchall()
        else:
            rows = con.execute(base+" ORDER BY run_date DESC LIMIT ?", (limit,)).fetchall()
        return [dict(r) for r in rows]


def get_bank_run_summary(run_id: str) -> Optional[Dict]:
    with _conn() as con:
        row = con.execute(
            "SELECT summary_json,bank_filename,erp_filename FROM bank_recon_runs WHERE run_id=?",
            (run_id,)
        ).fetchone()
        if row and row["summary_json"]:
            s = json.loads(row["summary_json"])
            s["_bank_filename"] = row["bank_filename"]
            s["_erp_filename"]  = row["erp_filename"]
            return s
    return None


# ── Payment Recon Logging ─────────────────────────────────────────────────────

def save_payment_run(data: Dict, user_id: int = None, user_name: str = "System",
                     company_id: int = None, client_id: int = None) -> str:
    import uuid
    run_id  = str(uuid.uuid4())[:12].upper().replace("-", "")
    company = data.get("company", "Unknown")
    period  = data.get("period",  "Unknown")
    summary = data.get("summary", {})

    # gateway_summaries is the list run_reconciliation() actually populates
    gw_totals = {}
    for g in data.get("gateway_summaries", []):
        if isinstance(g, dict) and g.get("gateway"):
            gw_totals[g["gateway"]] = float(
                g.get("stmt_receipts") or g.get("zoho_receipts") or 0
            )

    # gateway_gap = sum of absolute diffs across gateways with statements uploaded
    gateway_gap = round(sum(
        abs(float(g.get("diff") or 0))
        for g in data.get("gateway_summaries", [])
        if g.get("has_statement")
    ), 2)

    # outstanding INR derived from invoice_matching
    outstanding_inr = round(sum(
        float(r.get("BCY Amount", 0) or 0)
        for r in data.get("invoice_matching", [])
        if r.get("Status") == "Outstanding"
    ), 2)

    with _conn() as con:
        if not company_id:
            company_id = _get_or_create_company(con, company, created_by=user_id)
        con.execute("""
            INSERT INTO payment_recon_runs (
                run_id,company_id,company,period,run_by_user_id,run_by_name,
                total_invoices,matched_invoices,outstanding_invoices,
                total_collected_inr,total_outstanding_inr,gateway_gap_inr,
                gateway_totals_json,probable_matches_count,summary_json,client_id
            ) VALUES (?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?)
        """, (
            run_id, company_id, company, period, user_id, user_name,
            summary.get("total_invoices",  0),
            summary.get("matched",         0),
            summary.get("outstanding",     0),
            summary.get("total_collected", 0),
            outstanding_inr,
            gateway_gap,
            json.dumps(gw_totals), len(data.get("probable_matches", [])),
            json.dumps(data), client_id
        ))
        for g in data.get("gateway_summaries", []):
            if not isinstance(g, dict) or not g.get("gateway"):
                continue
            con.execute(
                "INSERT INTO payment_recon_gateway_summary"
                " (run_id,gateway,gateway_total,zoho_total,difference,missing_in_zoho,missing_in_gw)"
                " VALUES (?,?,?,?,?,?,?)",
                (run_id, g["gateway"],
                 float(g.get("stmt_receipts") or 0),
                 float(g.get("zoho_receipts") or 0),
                 float(g.get("diff") or 0), 0, 0)
            )
    logger.info(f"Payment run saved: {run_id} — {company} {period}")
    log_audit_event(
        module="payment", run_id=run_id, company=company, period=period,
        input_files={},
        user={"id": user_id, "email": "", "name": user_name},
        action="run_completed",
        notes=f"invoices={summary.get('total_invoices',0)} matched={summary.get('matched',0)} gateway_gap=Rs.{gateway_gap}",
    )
    return run_id


def get_payment_runs(requesting_user: Dict = None, limit: int = 24) -> List[Dict]:
    base = ("SELECT run_id,company,period,run_date,run_by_name,"
            "total_invoices,matched_invoices,outstanding_invoices,"
            "total_collected_inr,gateway_gap_inr,probable_matches_count,"
            "status,run_by_user_id,company_id FROM payment_recon_runs")
    with _conn() as con:
        if requesting_user and requesting_user.get("role") != "super_admin":
            cid, uid, role = (requesting_user.get("company_id"),
                              requesting_user.get("id"),
                              requesting_user.get("role"))
            if role == "company_admin":
                rows = con.execute(base+" WHERE company_id=? ORDER BY run_date DESC LIMIT ?",
                                   (cid, limit)).fetchall()
            else:
                rows = con.execute(base+" WHERE run_by_user_id=? ORDER BY run_date DESC LIMIT ?",
                                   (uid, limit)).fetchall()
        else:
            rows = con.execute(base+" ORDER BY run_date DESC LIMIT ?", (limit,)).fetchall()
        return [dict(r) for r in rows]


def get_payment_run_data(run_id: str) -> Optional[Dict]:
    with _conn() as con:
        row = con.execute(
            "SELECT summary_json FROM payment_recon_runs WHERE run_id=?", (run_id,)
        ).fetchone()
        if row and row["summary_json"]:
            return json.loads(row["summary_json"])
    return None


# ── Payment Exception Carry-Forward ──────────────────────────────────────────

def _make_exception_id(company: str, gateway: str, remark: str,
                        currency: str, amount_inr: float,
                        txn_date: str, invoice_no: str) -> str:
    """
    Deterministic fingerprint for an exception so the same transaction
    is recognised across multiple months rather than creating duplicates.

    Key fields: company + gateway + remark_type + currency + amount (rounded
    to nearest rupee) + txn_date (date part only) + invoice_no (if present).
    Amount is rounded to avoid float noise; date is truncated to YYYY-MM-DD.
    """
    import hashlib as _hl
    remark_short = remark[:40].lower().strip()
    amount_key   = str(round(float(amount_inr or 0)))
    date_key     = str(txn_date or "")[:10]
    inv_key      = str(invoice_no or "").strip()
    raw = f"{company}|{gateway}|{remark_short}|{currency}|{amount_key}|{date_key}|{inv_key}"
    return _hl.md5(raw.encode()).hexdigest()[:16]


def save_payment_exceptions(
    company: str,
    company_id: int,
    period: str,
    run_id: str,
    exceptions: List[Dict],
) -> Dict:
    """
    Upsert payment exceptions for the current run.

    For each incoming exception:
      - If an open exception with the same fingerprint already exists →
        increment months_pending, update last_seen fields.
      - If no match → insert as new open exception.

    After processing current exceptions, any previously-open exception whose
    fingerprint is NOT in the current batch is marked 'resolved' automatically
    (it disappeared from this period's run, meaning it was fixed).

    Returns a summary dict with new / carried / resolved counts.
    """
    if not exceptions:
        return {"new": 0, "carried_forward": 0, "resolved": 0}

    new_count      = 0
    carried_count  = 0
    resolved_count = 0

    # Build fingerprint set for current run
    current_ids: set = set()
    for exc in exceptions:
        eid = _make_exception_id(
            company,
            exc.get("gateway", ""),
            exc.get("remark", ""),
            exc.get("currency", "INR"),
            exc.get("amount_inr", exc.get("inr_stmt", exc.get("inr_books", 0))),
            exc.get("txn_date", exc.get("date", "")),
            exc.get("invoice_no", exc.get("invoice", "")),
        )
        exc["_exception_id"] = eid
        current_ids.add(eid)

    with _conn() as con:
        # ── Fetch all open exceptions for this company ────────────────────
        open_rows = con.execute(
            "SELECT exception_id FROM payment_exceptions"
            " WHERE company_id=? AND status='open'",
            (company_id,)
        ).fetchall()
        open_ids = {r["exception_id"] for r in open_rows}

        # ── Upsert current exceptions ─────────────────────────────────────
        for exc in exceptions:
            eid = exc["_exception_id"]
            amount_inr = float(exc.get("amount_inr",
                               exc.get("inr_stmt",
                               exc.get("inr_books", 0))) or 0)

            if eid in open_ids:
                # Carry forward: bump months_pending, update last_seen
                con.execute("""
                    UPDATE payment_exceptions
                    SET months_pending   = months_pending + 1,
                        last_seen_period = ?,
                        last_seen_run_id = ?,
                        detail_json      = ?
                    WHERE exception_id = ? AND status = 'open'
                """, (
                    period, run_id,
                    json.dumps(exc),
                    eid,
                ))
                carried_count += 1
            else:
                # New exception
                con.execute("""
                    INSERT OR IGNORE INTO payment_exceptions (
                        exception_id, company_id, company, gateway, remark,
                        currency, amount_fc, amount_inr,
                        customer, invoice_no, txn_date,
                        first_seen_period, last_seen_period,
                        first_seen_run_id, last_seen_run_id,
                        months_pending, status, detail_json
                    ) VALUES (?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,1,'open',?)
                """, (
                    eid, company_id, company,
                    exc.get("gateway", ""),
                    exc.get("remark", ""),
                    exc.get("currency", "INR"),
                    float(exc.get("fc", exc.get("amount_fc", 0)) or 0),
                    amount_inr,
                    exc.get("customer", ""),
                    exc.get("invoice_no", exc.get("invoice", "")),
                    str(exc.get("txn_date", exc.get("date", "")))[:16],
                    period, period,
                    run_id, run_id,
                    json.dumps(exc),
                ))
                new_count += 1

        # ── Auto-resolve exceptions absent from this run ──────────────────
        vanished_ids = open_ids - current_ids
        for eid in vanished_ids:
            con.execute("""
                UPDATE payment_exceptions
                SET status           = 'resolved',
                    resolved_period  = ?,
                    resolved_run_id  = ?
                WHERE exception_id = ? AND status = 'open'
            """, (period, run_id, eid))
            resolved_count += 1

    logger.info(
        f"Payment exceptions [{company} {period}]: "
        f"{new_count} new, {carried_count} carried forward, {resolved_count} resolved"
    )
    return {"new": new_count, "carried_forward": carried_count, "resolved": resolved_count}


def get_open_exceptions(company_id: int, gateway: str = None) -> List[Dict]:
    """
    Return all open (unresolved) exceptions for a company,
    optionally filtered by gateway. Sorted by months_pending DESC.
    """
    with _conn() as con:
        if gateway:
            rows = con.execute(
                "SELECT * FROM payment_exceptions"
                " WHERE company_id=? AND status='open' AND gateway=?"
                " ORDER BY months_pending DESC, first_seen_period ASC",
                (company_id, gateway)
            ).fetchall()
        else:
            rows = con.execute(
                "SELECT * FROM payment_exceptions"
                " WHERE company_id=? AND status='open'"
                " ORDER BY months_pending DESC, gateway, first_seen_period ASC",
                (company_id,)
            ).fetchall()
        return [dict(r) for r in rows]


def get_exception_history(company_id: int, limit: int = 100) -> List[Dict]:
    """Return full exception history (open + resolved) for audit trail."""
    with _conn() as con:
        rows = con.execute(
            "SELECT * FROM payment_exceptions"
            " WHERE company_id=?"
            " ORDER BY CASE status WHEN 'open' THEN 0 ELSE 1 END,"
            "          months_pending DESC, first_seen_period ASC"
            " LIMIT ?",
            (company_id, limit)
        ).fetchall()
        return [dict(r) for r in rows]


def get_exception_summary(company_id: int) -> Dict:
    """
    Quick counts for dashboard / report header.
    Returns: open_count, carried_count (open AND months_pending > 1),
             total_amount_at_risk, resolved_this_run.
    """
    with _conn() as con:
        open_rows = con.execute(
            "SELECT gateway, months_pending, amount_inr"
            " FROM payment_exceptions WHERE company_id=? AND status='open'",
            (company_id,)
        ).fetchall()

    open_count    = len(open_rows)
    carried_count = sum(1 for r in open_rows if r["months_pending"] > 1)
    amount_at_risk = round(sum(r["amount_inr"] for r in open_rows), 2)

    by_gateway: Dict[str, Dict] = {}
    for r in open_rows:
        gw = r["gateway"]
        if gw not in by_gateway:
            by_gateway[gw] = {"count": 0, "amount": 0.0, "max_months": 0}
        by_gateway[gw]["count"]     += 1
        by_gateway[gw]["amount"]    += r["amount_inr"]
        by_gateway[gw]["max_months"] = max(by_gateway[gw]["max_months"], r["months_pending"])

    return {
        "open_count":      open_count,
        "carried_count":   carried_count,
        "amount_at_risk":  amount_at_risk,
        "by_gateway":      by_gateway,
    }


# ── Dashboard & Trends ────────────────────────────────────────────────────────

def get_dashboard_summary(company: str = None) -> Dict:
    with _conn() as con:
        bank = None
        row = con.execute(
            "SELECT company,period,run_date,match_rate,status,"
            "matched_count,unmatched_bank,closing_balance,run_by_name"
            " FROM bank_recon_runs" +
            (" WHERE company=? ORDER BY run_date DESC LIMIT 1" if company else
             " ORDER BY run_date DESC LIMIT 1"),
            (company,) if company else ()
        ).fetchone()
        bank = dict(row) if row else None

        row2 = con.execute(
            "SELECT company,period,run_date,status,run_by_name,"
            "total_collected_inr,gateway_gap_inr"
            " FROM payment_recon_runs" +
            (" WHERE company=? ORDER BY run_date DESC LIMIT 1" if company else
             " ORDER BY run_date DESC LIMIT 1"),
            (company,) if company else ()
        ).fetchone()
        payment = dict(row2) if row2 else None

    gst_latest = None
    try:
        from logger_service import get_run_log, get_all_gstins
        gstins = get_all_gstins()
        if gstins:
            runs = get_run_log(gstins[0])
            if runs:
                gst_latest = runs[-1]
    except:
        pass

    return {"bank": bank, "payment": payment, "gst": gst_latest}


def get_trend_data(company: str, module: str = "bank", months: int = 6) -> List[Dict]:
    with _conn() as con:
        if module == "bank":
            rows = con.execute(
                "SELECT period,match_rate,matched_count,unmatched_bank,"
                "deposit_diff,closing_balance,run_date FROM bank_recon_runs"
                " WHERE company=? ORDER BY run_date DESC LIMIT ?",
                (company, months)
            ).fetchall()
        else:
            rows = con.execute(
                "SELECT period,total_collected_inr,outstanding_invoices,"
                "gateway_gap_inr,run_date FROM payment_recon_runs"
                " WHERE company=? ORDER BY run_date DESC LIMIT ?",
                (company, months)
            ).fetchall()
        return [dict(r) for r in reversed(rows)]


# ── Password Reset ────────────────────────────────────────────────────────────

import string as _string

def _generate_temp_password(length: int = 10) -> str:
    """Generate a readable temporary password — letters + digits, no confusing chars."""
    alphabet = [c for c in (_string.ascii_letters + _string.digits)
                if c not in 'O0Il1']
    import random
    rng = random.SystemRandom()
    # Ensure at least one uppercase, one lowercase, one digit
    pwd = [rng.choice(_string.ascii_uppercase.replace('I','').replace('O','')),
           rng.choice(_string.ascii_lowercase.replace('l','')),
           rng.choice(_string.digits.replace('0',''))]
    pwd += [rng.choice(alphabet) for _ in range(length - 3)]
    rng.shuffle(pwd)
    return ''.join(pwd)


def forgot_password(email: str) -> Dict:
    """
    Generate a temp password. Blocked for super_admin — that account
    can only be accessed via the FINRECON_SUPER_KEY env variable.
    Always returns ok:True even if email not found (security — don't reveal existence).
    """
    with _conn() as con:
        user = con.execute(
            "SELECT id,name,email,role FROM users"
            " WHERE email=? AND is_active=1 AND deleted_at IS NULL", (email,)
        ).fetchone()
        if not user:
            return {"ok": True, "found": False}
        if user["role"] == "super_admin":
            # Never allow password reset for super admin via email flow
            return {"ok": True, "found": False}
        temp_pw = _generate_temp_password()
        con.execute("UPDATE users SET password_hash=? WHERE id=?",
                    (_hash_password(temp_pw), user["id"]))
        return {"ok": True, "found": True,
                "temp_password": temp_pw,
                "name": user["name"], "email": user["email"]}


def admin_reset_password(target_user_id: int, new_password: str,
                          requesting_user: Dict) -> Dict:
    """Admin sets a temp password for a user. Super admin password cannot be reset this way."""
    if len(new_password) < 8:
        return {"ok": False, "error": "Password must be at least 8 characters"}
    with _conn() as con:
        target = con.execute("SELECT * FROM users WHERE id=?", (target_user_id,)).fetchone()
        if not target:
            return {"ok": False, "error": "User not found"}
        if target["role"] == "super_admin":
            return {"ok": False, "error": "Super admin password cannot be reset here"}
        role = requesting_user.get("role", "")
        if role == "super_admin":
            pass
        elif role == "company_admin":
            if target["company_id"] != requesting_user["company_id"]:
                return {"ok": False, "error": "Not in your company"}
        else:
            return {"ok": False, "error": "No permission"}
        con.execute("UPDATE users SET password_hash=? WHERE id=?",
                    (_hash_password(new_password), target_user_id))
        return {"ok": True, "email": target["email"], "name": target["name"]}


# ── Profile Updates ───────────────────────────────────────────────────────────

def change_email(user_id: int, new_email: str, password: str) -> Dict:
    """Change a user's email — requires password confirmation."""
    new_email = new_email.strip().lower()
    if not new_email or '@' not in new_email:
        return {"ok": False, "error": "Invalid email address"}
    with _conn() as con:
        user = con.execute("SELECT password_hash,role FROM users WHERE id=?", (user_id,)).fetchone()
        if not user or not _verify_password(password, user["password_hash"]):
            return {"ok": False, "error": "Current password incorrect"}
        if user["role"] == "super_admin":
            return {"ok": False, "error": "Super admin email cannot be changed here"}
        existing = con.execute("SELECT id FROM users WHERE email=? AND id!=?",
                               (new_email, user_id)).fetchone()
        if existing:
            return {"ok": False, "error": "Email already in use by another account"}
        con.execute("UPDATE users SET email=? WHERE id=?", (new_email, user_id))
        return {"ok": True}


def update_profile_name(user_id: int, new_name: str) -> Dict:
    """Update display name."""
    new_name = new_name.strip()
    if not new_name or len(new_name) < 2:
        return {"ok": False, "error": "Name must be at least 2 characters"}
    with _conn() as con:
        con.execute("UPDATE users SET name=? WHERE id=?", (new_name, user_id))
        return {"ok": True}


# ── Approval / Rejection ──────────────────────────────────────────────────────

def get_pending_users() -> List[Dict]:
    """List all users awaiting super admin approval."""
    with _conn() as con:
        rows = con.execute(
            "SELECT u.id,u.name,u.email,u.role,u.created_at,"
            " c.name AS company_name, u.company_id"
            " FROM users u LEFT JOIN companies c ON u.company_id=c.id"
            " WHERE u.approved=0 AND u.deleted_at IS NULL"
            " ORDER BY u.created_at ASC"
        ).fetchall()
        return [dict(r) for r in rows]


def approve_user(user_id: int, requesting_user: Dict) -> Dict:
    """Super admin approves a pending registration."""
    if requesting_user.get("role") != "super_admin":
        return {"ok": False, "error": "Super admin only"}
    with _conn() as con:
        user = con.execute("SELECT * FROM users WHERE id=?", (user_id,)).fetchone()
        if not user:
            return {"ok": False, "error": "User not found"}
        if user["deleted_at"]:
            return {"ok": False, "error": "User is deleted"}
        con.execute("UPDATE users SET approved=1, is_active=1 WHERE id=?", (user_id,))
        return {"ok": True, "email": user["email"], "name": user["name"],
                "company_id": user["company_id"]}


def reject_user(user_id: int, requesting_user: Dict, reason: str = "") -> Dict:
    """Super admin rejects a pending registration — deletes the record entirely."""
    if requesting_user.get("role") != "super_admin":
        return {"ok": False, "error": "Super admin only"}
    with _conn() as con:
        user = con.execute("SELECT * FROM users WHERE id=?", (user_id,)).fetchone()
        if not user:
            return {"ok": False, "error": "User not found"}
        # Hard-delete pending users — they have no data yet
        con.execute("DELETE FROM users WHERE id=? AND approved=0", (user_id,))
        return {"ok": True, "email": user["email"], "name": user["name"]}


# ── Soft Delete / Restore ─────────────────────────────────────────────────────

def delete_user(user_id: int, requesting_user: Dict) -> Dict:
    """
    Soft-delete a user:
    - Anonymise name + email so PII is removed
    - Keep all reconciliation runs (visible to company_admin + super_admin)
    - Kill all active sessions
    - Only super_admin can delete company_admin; company_admin can delete viewer/user
    """
    with _conn() as con:
        target = con.execute("SELECT * FROM users WHERE id=?", (user_id,)).fetchone()
        if not target:
            return {"ok": False, "error": "User not found"}
        if target["deleted_at"]:
            return {"ok": False, "error": "User already deleted"}
        if target["role"] == "super_admin":
            return {"ok": False, "error": "Super admin cannot be deleted"}

        req_role = requesting_user.get("role", "")
        if req_role == "super_admin":
            pass
        elif req_role == "company_admin":
            if target["company_id"] != requesting_user["company_id"]:
                return {"ok": False, "error": "Not in your company"}
            if target["role"] == "company_admin":
                return {"ok": False, "error": "Cannot delete another company admin — contact super admin"}
        else:
            return {"ok": False, "error": "No permission"}

        now = datetime.now().isoformat()
        anon_email = f"deleted_{user_id}@removed.finrecon"
        con.execute(
            "UPDATE users SET name=?,email=?,is_active=0,"
            " deleted_at=?,deleted_by=? WHERE id=?",
            ("[Deleted User]", anon_email, now, requesting_user["id"], user_id)
        )
        # Kill all sessions immediately
        con.execute("DELETE FROM sessions WHERE user_id=?", (user_id,))
        return {"ok": True, "was_email": target["email"], "was_name": target["name"]}


def restore_user(user_id: int, new_email: str, requesting_user: Dict) -> Dict:
    """
    Super admin restores a soft-deleted user.
    Account starts as approved=0 — must be re-approved before login.
    Requires a new email since the original was anonymised.
    """
    if requesting_user.get("role") != "super_admin":
        return {"ok": False, "error": "Super admin only"}
    new_email = new_email.strip().lower()
    if not new_email or '@' not in new_email:
        return {"ok": False, "error": "Valid email required for restore"}
    with _conn() as con:
        target = con.execute("SELECT * FROM users WHERE id=?", (user_id,)).fetchone()
        if not target:
            return {"ok": False, "error": "User not found"}
        if not target["deleted_at"]:
            return {"ok": False, "error": "User is not deleted"}
        if con.execute("SELECT 1 FROM users WHERE email=? AND id!=?",
                       (new_email, user_id)).fetchone():
            return {"ok": False, "error": "Email already in use"}
        con.execute(
            "UPDATE users SET email=?,name=?,deleted_at=NULL,deleted_by=NULL,"
            " is_active=0,approved=0 WHERE id=?",
            (new_email, f"Restored User ({new_email})", user_id)
        )
        return {"ok": True, "user_id": user_id, "email": new_email}


# ── Error Log ─────────────────────────────────────────────────────────────────

def log_error(module: str, error_type: str, error_msg: str, traceback_str: str,
              user: Dict = None) -> None:
    """Save a reconciliation error to the error_log table."""
    try:
        with _conn() as con:
            con.execute(
                "INSERT INTO error_log"
                " (module,user_id,user_email,company,error_type,error_msg,traceback)"
                " VALUES (?,?,?,?,?,?,?)",
                (
                    module,
                    user.get("id")           if user else None,
                    user.get("email")        if user else None,
                    user.get("company_name") if user else None,
                    error_type,
                    error_msg[:2000],
                    traceback_str[:8000],
                )
            )
    except Exception as e:
        logger.warning(f"Failed to write error_log: {e}")


def get_error_log(limit: int = 50) -> List[Dict]:
    """Super admin only — returns recent errors."""
    with _conn() as con:
        rows = con.execute(
            "SELECT * FROM error_log ORDER BY occurred_at DESC LIMIT ?", (limit,)
        ).fetchall()
        return [dict(r) for r in rows]


# ── Client Management ─────────────────────────────────────────────────────────
# CA firm → Clients → Runs  (full multi-tenant hierarchy)
# company_id = the CA firm's workspace
# client_id  = the individual client (ABC Pvt Ltd, XYZ Traders, ...)
# Runs (bank / payment / GST) are tagged with client_id so all history
# is isolated per client and queryable in one place.

def create_client(
    name: str,
    company_id: int,
    created_by: int,
    gstin: str = "",
    pan: str = "",
    contact_name: str = "",
    contact_email: str = "",
    industry: str = "",
    notes: str = "",
) -> Dict:
    """Create a new client for a CA firm workspace."""
    name = name.strip()
    if not name:
        return {"ok": False, "error": "Client name is required"}
    if len(name) < 2:
        return {"ok": False, "error": "Client name must be at least 2 characters"}
    with _conn() as con:
        # Check for duplicate name within this company
        existing = con.execute(
            "SELECT id FROM clients WHERE company_id=? AND LOWER(name)=LOWER(?) AND is_active=1",
            (company_id, name)
        ).fetchone()
        if existing:
            return {"ok": False, "error": f"A client named '{name}' already exists"}
        client_id = con.execute(
            "INSERT INTO clients (company_id,name,gstin,pan,contact_name,contact_email,"
            "industry,notes,created_by) VALUES (?,?,?,?,?,?,?,?,?)",
            (company_id, name, gstin.strip(), pan.strip(), contact_name.strip(),
             contact_email.strip(), industry.strip(), notes.strip(), created_by)
        ).lastrowid
        return {"ok": True, "client_id": client_id}


def list_clients(company_id: int, include_inactive: bool = False) -> List[Dict]:
    """Return all clients for a company workspace, with latest run summary per module."""
    with _conn() as con:
        where = "WHERE c.company_id=?" if include_inactive else \
                "WHERE c.company_id=? AND c.is_active=1"
        rows = con.execute(
            f"""
            SELECT c.*,
                   (SELECT COUNT(*) FROM bank_recon_runs    WHERE client_id=c.id) AS bank_runs,
                   (SELECT COUNT(*) FROM payment_recon_runs WHERE client_id=c.id) AS pay_runs,
                   (SELECT match_rate FROM bank_recon_runs  WHERE client_id=c.id
                    ORDER BY run_date DESC LIMIT 1) AS last_bank_rate,
                   (SELECT period    FROM bank_recon_runs   WHERE client_id=c.id
                    ORDER BY run_date DESC LIMIT 1) AS last_bank_period,
                   (SELECT run_date  FROM bank_recon_runs   WHERE client_id=c.id
                    ORDER BY run_date DESC LIMIT 1) AS last_run_date
            FROM clients c
            {where}
            ORDER BY c.name
            """,
            (company_id,)
        ).fetchall()
        return [dict(r) for r in rows]


def get_client(client_id: int, company_id: int) -> Optional[Dict]:
    """Get a single client — validates it belongs to the requesting company."""
    with _conn() as con:
        row = con.execute(
            "SELECT * FROM clients WHERE id=? AND company_id=?",
            (client_id, company_id)
        ).fetchone()
        return dict(row) if row else None


def update_client(
    client_id: int,
    company_id: int,
    name: str = None,
    gstin: str = None,
    pan: str = None,
    contact_name: str = None,
    contact_email: str = None,
    industry: str = None,
    notes: str = None,
) -> Dict:
    """Update client details. Only provided fields are changed."""
    with _conn() as con:
        row = con.execute(
            "SELECT * FROM clients WHERE id=? AND company_id=?",
            (client_id, company_id)
        ).fetchone()
        if not row:
            return {"ok": False, "error": "Client not found"}

        updates, params = [], []
        field_map = {
            "name": name, "gstin": gstin, "pan": pan,
            "contact_name": contact_name, "contact_email": contact_email,
            "industry": industry, "notes": notes,
        }
        for col, val in field_map.items():
            if val is not None:
                updates.append(f"{col}=?")
                params.append(val.strip() if isinstance(val, str) else val)

        if not updates:
            return {"ok": True}   # nothing to change

        # Prevent duplicate name
        if name and name.strip():
            dup = con.execute(
                "SELECT id FROM clients WHERE company_id=? AND LOWER(name)=LOWER(?) AND id!=?",
                (company_id, name.strip(), client_id)
            ).fetchone()
            if dup:
                return {"ok": False, "error": f"Another client named '{name.strip()}' already exists"}

        params.append(client_id)
        con.execute(f"UPDATE clients SET {', '.join(updates)} WHERE id=?", params)
        return {"ok": True}


def toggle_client_active(client_id: int, company_id: int) -> Dict:
    """Toggle client active/inactive."""
    with _conn() as con:
        row = con.execute(
            "SELECT is_active FROM clients WHERE id=? AND company_id=?",
            (client_id, company_id)
        ).fetchone()
        if not row:
            return {"ok": False, "error": "Client not found"}
        new_state = 0 if row["is_active"] else 1
        con.execute("UPDATE clients SET is_active=? WHERE id=?", (new_state, client_id))
        return {"ok": True, "is_active": new_state}


def get_client_runs(client_id: int, company_id: int) -> Dict:
    """Return all bank + payment runs for a client."""
    with _conn() as con:
        # Security: verify client belongs to company
        client = con.execute(
            "SELECT id FROM clients WHERE id=? AND company_id=?",
            (client_id, company_id)
        ).fetchone()
        if not client:
            return {"bank": [], "payment": []}

        bank_rows = con.execute(
            "SELECT run_id,company,period,run_date,run_by_name,"
            "match_rate,unmatched_bank,unmatched_erp,closing_balance,status"
            " FROM bank_recon_runs WHERE client_id=? ORDER BY run_date DESC LIMIT 50",
            (client_id,)
        ).fetchall()

        pay_rows = con.execute(
            "SELECT run_id,company,period,run_date,run_by_name,"
            "total_collected_inr,gateway_gap_inr,status"
            " FROM payment_recon_runs WHERE client_id=? ORDER BY run_date DESC LIMIT 50",
            (client_id,)
        ).fetchall()

        return {
            "bank":    [dict(r) for r in bank_rows],
            "payment": [dict(r) for r in pay_rows],
        }


def get_client_summary(client_id: int, company_id: int) -> Dict:
    """Latest run summary per module for a client card / detail header."""
    with _conn() as con:
        client = con.execute(
            "SELECT * FROM clients WHERE id=? AND company_id=?",
            (client_id, company_id)
        ).fetchone()
        if not client:
            return {}

        bank = con.execute(
            "SELECT period,match_rate,unmatched_bank,closing_balance,run_date"
            " FROM bank_recon_runs WHERE client_id=? ORDER BY run_date DESC LIMIT 1",
            (client_id,)
        ).fetchone()

        pay = con.execute(
            "SELECT period,total_collected_inr,gateway_gap_inr,run_date"
            " FROM payment_recon_runs WHERE client_id=? ORDER BY run_date DESC LIMIT 1",
            (client_id,)
        ).fetchone()

        return {
            "client": dict(client),
            "bank":    dict(bank)  if bank else None,
            "payment": dict(pay)   if pay  else None,
        }


# ── Recurring Issue Detection ─────────────────────────────────────────────────
# Analyses run history to find problems that repeat across multiple periods.

def get_recurring_bank_issues(company_id: int, min_occurrences: int = 2,
                               look_back: int = 6) -> List[Dict]:
    """
    Scan the last `look_back` bank recon runs and surface issues that appear
    in `min_occurrences` or more periods.

    Issue types: persistent_unmatched_bank, persistent_unmatched_erp,
                 worsening_match_rate, recurring_deposit_diff,
                 recurring_withdrawal_diff.
    """
    with _conn() as con:
        rows = con.execute(
            "SELECT period, match_rate, unmatched_bank, unmatched_erp,"
            "       deposit_diff, withdrawal_diff, run_date"
            " FROM bank_recon_runs WHERE company_id=?"
            " ORDER BY run_date DESC LIMIT ?",
            (company_id, look_back)
        ).fetchall()

    if len(rows) < min_occurrences:
        return []

    runs   = [dict(r) for r in rows]
    issues = []

    def _flag(issue_type, description, matching_runs, severity):
        if len(matching_runs) < min_occurrences:
            return
        periods = [r["period"] for r in matching_runs if r.get("period")]
        issues.append({
            "issue_type":       issue_type,
            "module":           "Bank",
            "description":      description,
            "occurrences":      len(matching_runs),
            "periods_affected": periods,
            "last_seen_period": periods[0] if periods else "",
            "severity":         severity,
            "trend_direction":  "stable",
        })

    ub_runs = [r for r in runs if int(r.get("unmatched_bank") or 0) > 0]
    if ub_runs:
        avg_ub = round(sum(int(r.get("unmatched_bank") or 0) for r in ub_runs) / len(ub_runs), 1)
        _flag(
            "persistent_unmatched_bank",
            f"Unmatched bank transactions in {len(ub_runs)} of last {len(runs)} periods "
            f"(avg {avg_ub} entries/period) — need to be posted in Zoho Books",
            ub_runs, "HIGH" if len(ub_runs) >= 3 else "MEDIUM",
        )

    ue_runs = [r for r in runs if int(r.get("unmatched_erp") or 0) > 0]
    if ue_runs:
        avg_ue = round(sum(int(r.get("unmatched_erp") or 0) for r in ue_runs) / len(ue_runs), 1)
        _flag(
            "persistent_unmatched_erp",
            f"ERP entries without bank transactions in {len(ue_runs)} of last {len(runs)} periods "
            f"(avg {avg_ue} entries/period) — verify if payments were made",
            ue_runs, "HIGH" if len(ue_runs) >= 3 else "MEDIUM",
        )

    if len(runs) >= 3:
        rates = [float(r.get("match_rate") or 0) for r in runs[:3]]
        if rates[0] < rates[1] < rates[2]:
            drop = round(rates[2] - rates[0], 1)
            issues.append({
                "issue_type":       "worsening_match_rate",
                "module":           "Bank",
                "description":      f"Match rate declining {drop}% over last 3 periods "
                                    f"({rates[2]}% then {rates[1]}% then {rates[0]}%) "
                                    f"— investigate new unmatched transaction types",
                "occurrences":      3,
                "periods_affected": [r["period"] for r in runs[:3] if r.get("period")],
                "last_seen_period": runs[0].get("period", ""),
                "severity":         "HIGH" if drop > 5 else "MEDIUM",
                "trend_direction":  "worsening",
            })

    dep_runs = [r for r in runs if abs(float(r.get("deposit_diff") or 0)) > 1.0]
    if dep_runs:
        avg_diff = round(sum(abs(float(r.get("deposit_diff") or 0)) for r in dep_runs) / len(dep_runs), 2)
        _flag(
            "recurring_deposit_diff",
            f"Deposit total differs between bank and ERP in {len(dep_runs)} of last {len(runs)} periods "
            f"(avg gap Rs.{avg_diff:,.2f}) — check for missing deposit entries in Zoho Books",
            dep_runs, "MEDIUM",
        )

    wdr_runs = [r for r in runs if abs(float(r.get("withdrawal_diff") or 0)) > 1.0]
    if wdr_runs:
        avg_diff = round(sum(abs(float(r.get("withdrawal_diff") or 0)) for r in wdr_runs) / len(wdr_runs), 2)
        _flag(
            "recurring_withdrawal_diff",
            f"Withdrawal total differs between bank and ERP in {len(wdr_runs)} of last {len(runs)} periods "
            f"(avg gap Rs.{avg_diff:,.2f}) — check for unposted expense or vendor payments",
            wdr_runs, "MEDIUM",
        )

    sev_order = {"HIGH": 0, "MEDIUM": 1, "LOW": 2}
    issues.sort(key=lambda x: sev_order.get(x["severity"], 3))
    return issues


def get_recurring_payment_issues(company_id: int, min_occurrences: int = 2,
                                  look_back: int = 6) -> List[Dict]:
    """Scan payment recon runs for recurring gateway gaps or outstanding invoices."""
    with _conn() as con:
        rows = con.execute(
            "SELECT period, gateway_gap_inr, outstanding_invoices, run_date"
            " FROM payment_recon_runs WHERE company_id=?"
            " ORDER BY run_date DESC LIMIT ?",
            (company_id, look_back)
        ).fetchall()

    if len(rows) < min_occurrences:
        return []

    runs   = [dict(r) for r in rows]
    issues = []

    gap_runs = [r for r in runs if float(r.get("gateway_gap_inr") or 0) > 1.0]
    if len(gap_runs) >= min_occurrences:
        avg_gap = round(sum(float(r.get("gateway_gap_inr") or 0) for r in gap_runs) / len(gap_runs), 2)
        issues.append({
            "issue_type":       "recurring_gateway_gap",
            "module":           "Payment",
            "description":      f"Gateway settlement gap in {len(gap_runs)} of last {len(runs)} periods "
                                f"(avg Rs.{avg_gap:,.2f}) — check Cashfree/PhonePe settlement reports",
            "occurrences":      len(gap_runs),
            "periods_affected": [r["period"] for r in gap_runs if r.get("period")],
            "last_seen_period": gap_runs[0].get("period", "") if gap_runs else "",
            "severity":         "HIGH" if avg_gap > 10000 else "MEDIUM",
            "trend_direction":  "stable",
        })

    outs_runs = [r for r in runs if int(r.get("outstanding_invoices") or 0) > 0]
    if len(outs_runs) >= min_occurrences:
        avg_outs = round(sum(int(r.get("outstanding_invoices") or 0) for r in outs_runs) / len(outs_runs), 1)
        issues.append({
            "issue_type":       "recurring_outstanding_invoices",
            "module":           "Payment",
            "description":      f"Outstanding invoices in {len(outs_runs)} of last {len(runs)} periods "
                                f"(avg {avg_outs}/period) — review customer payment follow-up process",
            "occurrences":      len(outs_runs),
            "periods_affected": [r["period"] for r in outs_runs if r.get("period")],
            "last_seen_period": outs_runs[0].get("period", "") if outs_runs else "",
            "severity":         "MEDIUM",
            "trend_direction":  "stable",
        })

    return issues


# ── Init ──────────────────────────────────────────────────────────────────────
init_db()
