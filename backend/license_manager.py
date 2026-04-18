"""
license_manager.py — FinRecon license key system.

Two SKUs
--------
  free   Single-company mode. No license key required.
  pro    Multi-company + CA firm mode. Requires a valid license key.

License key format (v1)
-----------------------
  FR-<BASE32_PAYLOAD>-<CRC4>

  Payload (8 bytes, base32-encoded):
    [0]   SKU byte: 0x00=free, 0x01=pro
    [1-4] Expiry: days since 2024-01-01 (big-endian uint32), 0xFFFFFFFF = perpetual
    [5-7] Reserved (zeros)

  CRC4: last 4 hex chars of SHA-256(FR-<payload>+SECRET)

  In a real SaaS context you would generate keys server-side and store
  the secret out-of-band.  For this on-prem tool the secret is embedded
  but the hardware fingerprint ties the key to one machine.

Hardware fingerprint
--------------------
  SHA-256 of uuid.getnode() (MAC-based).  Stored in DB alongside the key
  to detect key sharing.  On first activation the fingerprint is locked;
  subsequent starts verify it matches.
"""

import hashlib
import json
import logging
import sqlite3
import uuid
from datetime import date, timedelta
from pathlib import Path
from typing import Dict, Optional, Tuple

logger = logging.getLogger(__name__)

_DB_PATH = Path(__file__).parent / "recon_data.db"
_KEY_SECRET = "finrecon_lic_2026_secret"   # change before distributing Pro builds
_EPOCH = date(2024, 1, 1)

# ── SKU definitions ─────────────────────────────────────────────────────────

SKU_FREE = "free"
SKU_PRO  = "pro"

SKU_LIMITS: Dict[str, Dict] = {
    SKU_FREE: {
        "max_companies": 1,
        "ca_firm_mode":  False,
        "multi_user":    False,
        "label":         "FinRecon Free",
    },
    SKU_PRO: {
        "max_companies": 999,
        "ca_firm_mode":  True,
        "multi_user":    True,
        "label":         "FinRecon Pro",
    },
}


# ── DB helpers ───────────────────────────────────────────────────────────────

def _conn() -> sqlite3.Connection:
    con = sqlite3.connect(str(_DB_PATH))
    con.row_factory = sqlite3.Row
    con.execute("PRAGMA journal_mode=WAL")
    return con


def _ensure_table():
    with _conn() as con:
        con.execute("""
            CREATE TABLE IF NOT EXISTS license_keys (
                id              INTEGER PRIMARY KEY AUTOINCREMENT,
                license_key     TEXT    NOT NULL UNIQUE,
                sku             TEXT    NOT NULL DEFAULT 'free',
                expiry_date     TEXT,           -- NULL = perpetual
                hardware_fp     TEXT,           -- locked on first activation
                activated_at    TEXT,
                is_active       INTEGER NOT NULL DEFAULT 1,
                notes           TEXT    NOT NULL DEFAULT ''
            )
        """)


# ── Hardware fingerprint ─────────────────────────────────────────────────────

def get_hardware_fingerprint() -> str:
    """Return SHA-256 of the machine's primary MAC address."""
    mac = uuid.getnode()
    return hashlib.sha256(str(mac).encode()).hexdigest()


# ── Key generation (server-side / admin use) ─────────────────────────────────

def generate_key(sku: str = SKU_PRO, days_valid: int = 0) -> str:
    """
    Generate a license key.

    days_valid = 0 means perpetual.
    """
    import base64
    import struct

    sku_byte = 0x01 if sku == SKU_PRO else 0x00
    if days_valid <= 0:
        expiry_days = 0xFFFFFFFF
    else:
        expiry_days = (date.today() - _EPOCH).days + days_valid

    payload_bytes = bytes([sku_byte]) + struct.pack(">I", expiry_days) + bytes(3)
    payload_b32 = base64.b32encode(payload_bytes).decode().rstrip("=")
    raw = f"FR-{payload_b32}"
    crc = hashlib.sha256(f"{raw}{_KEY_SECRET}".encode()).hexdigest()[:4].upper()
    return f"{raw}-{crc}"


# ── Key validation ────────────────────────────────────────────────────────────

def _decode_key(key: str) -> Tuple[bool, str, Optional[str], Optional[str]]:
    """
    Returns (valid: bool, error_msg: str, sku: str|None, expiry_date: str|None).
    """
    import base64
    import struct

    key = key.strip().upper()
    parts = key.split("-")
    if len(parts) != 3 or parts[0] != "FR":
        return False, "Invalid key format (expected FR-<payload>-<crc>)", None, None

    _, payload_b32, given_crc = parts
    raw = f"FR-{payload_b32}"
    expected_crc = hashlib.sha256(f"{raw}{_KEY_SECRET}".encode()).hexdigest()[:4].upper()
    if given_crc != expected_crc:
        return False, "Invalid key (checksum mismatch)", None, None

    try:
        # Pad base32 to multiple of 8
        padded = payload_b32 + "=" * (-len(payload_b32) % 8)
        payload_bytes = base64.b32decode(padded)
    except Exception:
        return False, "Invalid key (encoding error)", None, None

    if len(payload_bytes) < 5:
        return False, "Invalid key (payload too short)", None, None

    sku_byte = payload_bytes[0]
    expiry_days = struct.unpack(">I", payload_bytes[1:5])[0]

    sku = SKU_PRO if sku_byte == 0x01 else SKU_FREE

    expiry_date = None
    if expiry_days != 0xFFFFFFFF:
        expiry_dt = _EPOCH + timedelta(days=expiry_days)
        expiry_date = expiry_dt.isoformat()
        if expiry_dt < date.today():
            return False, f"Key expired on {expiry_date}", None, None

    return True, "", sku, expiry_date


# ── Activation ────────────────────────────────────────────────────────────────

def activate_key(key: str) -> Dict:
    """
    Validate and store a license key. Locks the hardware fingerprint on first use.
    Returns {"ok": bool, "error": str, "sku": str, "expiry": str|None}
    """
    _ensure_table()
    valid, err, sku, expiry = _decode_key(key)
    if not valid:
        return {"ok": False, "error": err, "sku": None, "expiry": None}

    hw_fp = get_hardware_fingerprint()
    from datetime import datetime
    now = datetime.utcnow().isoformat()

    with _conn() as con:
        row = con.execute(
            "SELECT * FROM license_keys WHERE license_key=?", (key.upper(),)
        ).fetchone()

        if row:
            if not row["is_active"]:
                return {"ok": False, "error": "Key has been deactivated", "sku": None, "expiry": None}
            # Already activated — verify hardware
            if row["hardware_fp"] and row["hardware_fp"] != hw_fp:
                return {
                    "ok": False,
                    "error": "Key is already activated on a different machine",
                    "sku": None, "expiry": None,
                }
            # Refresh expiry check
            if row["expiry_date"] and date.fromisoformat(row["expiry_date"]) < date.today():
                return {"ok": False, "error": "Key has expired", "sku": None, "expiry": None}
            return {"ok": True, "error": "", "sku": row["sku"], "expiry": row["expiry_date"]}

        # New activation
        con.execute(
            """INSERT INTO license_keys
               (license_key, sku, expiry_date, hardware_fp, activated_at, is_active)
               VALUES (?,?,?,?,?,1)""",
            (key.upper(), sku, expiry, hw_fp, now),
        )

    logger.info(f"License activated: sku={sku} expiry={expiry} hw={hw_fp[:12]}...")
    return {"ok": True, "error": "", "sku": sku, "expiry": expiry}


# ── Runtime check (called at startup) ────────────────────────────────────────

_cached_plan: Optional[Dict] = None


def get_current_plan() -> Dict:
    """
    Return the active license plan.  Falls back to 'free' if no key is stored.
    Result is cached for the process lifetime.
    """
    global _cached_plan
    if _cached_plan is not None:
        return _cached_plan

    _ensure_table()
    hw_fp = get_hardware_fingerprint()

    with _conn() as con:
        row = con.execute(
            """SELECT * FROM license_keys
               WHERE is_active=1
               ORDER BY id DESC LIMIT 1"""
        ).fetchone()

    if not row:
        _cached_plan = {**SKU_LIMITS[SKU_FREE], "sku": SKU_FREE, "expiry": None, "key": None}
        return _cached_plan

    # Verify hardware and expiry
    if row["hardware_fp"] and row["hardware_fp"] != hw_fp:
        logger.warning("License hardware mismatch — running as Free")
        _cached_plan = {**SKU_LIMITS[SKU_FREE], "sku": SKU_FREE, "expiry": None, "key": None}
        return _cached_plan

    if row["expiry_date"] and date.fromisoformat(row["expiry_date"]) < date.today():
        logger.warning(f"License expired on {row['expiry_date']} — running as Free")
        _cached_plan = {**SKU_LIMITS[SKU_FREE], "sku": SKU_FREE, "expiry": None, "key": None}
        return _cached_plan

    sku = row["sku"] if row["sku"] in SKU_LIMITS else SKU_FREE
    _cached_plan = {
        **SKU_LIMITS[sku],
        "sku":    sku,
        "expiry": row["expiry_date"],
        "key":    row["license_key"],
    }
    logger.info(f"License: {_cached_plan['label']} (expiry={row['expiry_date']})")
    return _cached_plan


def require_pro(feature_name: str = "This feature") -> None:
    """Raise ValueError if the current plan is not Pro."""
    plan = get_current_plan()
    if plan["sku"] != SKU_PRO:
        raise ValueError(
            f"{feature_name} requires FinRecon Pro. "
            "Activate a Pro license key in Settings → License."
        )
