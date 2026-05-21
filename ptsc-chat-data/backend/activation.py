"""Activation key model — ORCA VN Year 1 direct-sales flow.

Manual key issuance (CLI) + single-org redemption. No Stripe required.
Key format: ORCA-{TIER}-{8chars} where chars are from the Crockford-like
alphabet ABCDEFGHJKLMNPQRSTUVWXYZ23456789 (excludes 0/1/I/O).
"""
from __future__ import annotations

import re
import secrets
import sqlite3
from typing import Any, Literal

from config import settings
from observability import utcnow_iso

# ─── Tier constants ───────────────────────────────────────────────────────────

TIER_SEAT_LIMITS: dict[str, int] = {
    "starter": 3,
    "growth": 10,
    "business": 30,
}

TIER_FEATURES: dict[str, list[str]] = {
    "starter": ["chat", "1_template", "data_import", "briefing_daily"],
    "growth": [
        "chat", "1_template", "data_import", "all_templates", "kpi_editor", "personas",
        "briefing_daily", "briefing_recipients",
    ],
    "business": [
        "chat", "1_template", "data_import",
        "all_templates", "kpi_editor", "personas",
        "priority_support", "audit_export", "tenant_isolation_dedicated",
        "briefing_daily", "briefing_recipients", "briefing_multi",
    ],
}

# Alphabet: A-H, J-N, P-Z (skips I, O), 2-9 (skips 0, 1) → 32 chars
_ALPHABET = "ABCDEFGHJKLMNPQRSTUVWXYZ23456789"

# Regex matching the FE validator pattern
_KEY_RE = re.compile(r"^ORCA-(STARTER|GROWTH|BUSINESS)-([A-HJ-NP-Z2-9]{8})$")


# ─── DB helpers ───────────────────────────────────────────────────────────────

def _db_path() -> str:
    try:
        import main as _main  # local import to pick up patched DB_PATH in tests
        return _main.DB_PATH
    except Exception:
        return settings.DB_PATH


def _connect() -> sqlite3.Connection:
    conn = sqlite3.connect(_db_path())
    conn.row_factory = sqlite3.Row
    return conn


# ─── Key generation ───────────────────────────────────────────────────────────

def generate_key(tier: Literal["starter", "growth", "business"]) -> str:
    """Generate a new, unredeemed activation key string.

    Does NOT write to the DB. Caller is responsible for persisting the key.
    """
    tier_norm = tier.lower()
    if tier_norm not in TIER_SEAT_LIMITS:
        raise ValueError(f"Unknown tier: {tier!r}")
    suffix = "".join(secrets.choice(_ALPHABET) for _ in range(8))
    return f"ORCA-{tier_norm.upper()}-{suffix}"


# ─── Key lookup ───────────────────────────────────────────────────────────────

def validate_key(key: str) -> dict[str, Any] | None:
    """Return the activation_keys row if the key exists and is not yet redeemed.

    Returns None if:
    - key format is invalid
    - key not found in DB
    - key has already been redeemed
    """
    if not _KEY_RE.match(str(key or "").strip().upper()):
        return None
    normalized = str(key or "").strip().upper()
    conn = _connect()
    try:
        row = conn.execute(
            "SELECT * FROM activation_keys WHERE key = ?", (normalized,)
        ).fetchone()
    finally:
        conn.close()
    if row is None:
        return None
    record = dict(row)
    if record.get("redeemed_at"):
        return None  # already redeemed
    return record


def lookup_key(key: str) -> dict[str, Any] | None:
    """Return the activation_keys row regardless of redemption status."""
    normalized = str(key or "").strip().upper()
    conn = _connect()
    try:
        row = conn.execute(
            "SELECT * FROM activation_keys WHERE key = ?", (normalized,)
        ).fetchone()
        return dict(row) if row else None
    finally:
        conn.close()


# ─── Key redemption ───────────────────────────────────────────────────────────

def redeem_key(
    *,
    key: str,
    org_id: str,
    user_id: str,
    user_email: str = "",
) -> dict[str, Any]:
    """Atomically redeem an activation key for an org.

    Steps (all in one transaction):
    1. Lock row + verify not redeemed
    2. Check issued_to_email matches caller (if set)
    3. Update activation_keys.redeemed_by_* / redeemed_at
    4. Update orgs: tier, seat_limit, activated_at, plan → 'active'
    5. Promote calling user from 'trial' → 'admin' in org_members
    6. Write audit log action='org.activated'

    Raises:
        ValueError("not_found") if key doesn't exist
        ValueError("already_redeemed") if key was already used
        ValueError("email_mismatch") if issued_to_email set and doesn't match
    """
    normalized_key = str(key or "").strip().upper()
    normalized_email = str(user_email or "").strip().lower()
    now = utcnow_iso()

    conn = sqlite3.connect(_db_path(), isolation_level=None)
    conn.row_factory = sqlite3.Row
    try:
        conn.execute("BEGIN IMMEDIATE")

        row = conn.execute(
            "SELECT * FROM activation_keys WHERE key = ?", (normalized_key,)
        ).fetchone()

        if row is None:
            conn.execute("ROLLBACK")
            raise ValueError("not_found")

        record = dict(row)

        if record.get("redeemed_at"):
            conn.execute("ROLLBACK")
            raise ValueError("already_redeemed")

        issued_to = str(record.get("issued_to_email") or "").strip().lower()
        if issued_to and normalized_email and issued_to != normalized_email:
            conn.execute("ROLLBACK")
            raise ValueError("email_mismatch")

        tier = str(record["tier"]).lower()
        seat_limit = TIER_SEAT_LIMITS.get(tier, 3)

        # 1. Mark key as redeemed
        conn.execute(
            """
            UPDATE activation_keys
            SET redeemed_by_org_id = ?,
                redeemed_by_user_id = ?,
                redeemed_at = ?
            WHERE key = ?
            """,
            (org_id, user_id, now, normalized_key),
        )

        # 2. Update org tier + plan
        conn.execute(
            """
            UPDATE orgs
            SET tier = ?,
                seat_limit = ?,
                activation_key = ?,
                activated_at = ?,
                plan = 'active',
                updated_at = ?
            WHERE org_id = ?
            """,
            (tier, seat_limit, normalized_key, now, now, org_id),
        )

        # 3. Promote calling user from trial → admin
        conn.execute(
            """
            UPDATE org_members
            SET role = 'admin'
            WHERE org_id = ? AND user_id = ? AND role = 'trial'
            """,
            (org_id, user_id),
        )

        # 4. Audit log
        try:
            conn.execute(
                """
                INSERT INTO audit_log
                    (tenant_id, user_id, user_role, action, source, created_at)
                VALUES (?, ?, 'admin', 'org.activated', 'activation_key', ?)
                """,
                (org_id, user_id, now),
            )
        except Exception:
            pass  # don't block on audit log failure

        conn.execute("COMMIT")

        updated_record = dict(record)
        updated_record.update(
            redeemed_by_org_id=org_id,
            redeemed_by_user_id=user_id,
            redeemed_at=now,
        )
        return updated_record

    except ValueError:
        raise
    except Exception:
        try:
            conn.execute("ROLLBACK")
        except Exception:
            pass
        raise
    finally:
        conn.close()
