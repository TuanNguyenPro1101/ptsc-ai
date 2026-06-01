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
        "briefing_daily", "briefing_recipients", "web_search",
    ],
    "business": [
        "chat", "1_template", "data_import",
        "all_templates", "kpi_editor", "personas",
        "priority_support", "audit_export", "tenant_isolation_dedicated",
        "briefing_daily", "briefing_recipients", "briefing_multi", "web_search",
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


# ─── Postgres control-plane (prod) ─────────────────────────────────────────────
# In production DATA_CONNECTOR=postgres, orgs/org_members/activation_keys live in
# Postgres (see org_store + infra/postgres/init/012_org_activation.sql). The
# SQLite path below is kept byte-identical for demo / unit tests.

_PG_ACTIVATION_KEYS_DDL = """
    CREATE TABLE IF NOT EXISTS public.activation_keys (
        key TEXT PRIMARY KEY,
        tier TEXT NOT NULL,
        seat_limit INTEGER NOT NULL,
        issued_to_email TEXT,
        issued_by TEXT NOT NULL,
        issued_at TIMESTAMPTZ NOT NULL,
        redeemed_by_org_id TEXT,
        redeemed_by_user_id TEXT,
        redeemed_at TIMESTAMPTZ,
        notes TEXT,
        CHECK (tier IN ('starter', 'growth', 'business'))
    )
"""


def _use_postgres() -> bool:
    return str(settings.DATA_CONNECTOR or "").strip().lower() == "postgres"


def _pg_acquire():
    """Pooled Postgres connection for control-plane writes (public schema)."""
    from postgres_pool import acquire

    return acquire(settings.DATABASE_URL)


def _ensure_pg_activation_keys(conn) -> None:
    conn.execute(_PG_ACTIVATION_KEYS_DDL)


def _fetch_key_row(normalized_key: str) -> dict[str, Any] | None:
    """Return the raw activation_keys row (sqlite or postgres) or None."""
    if _use_postgres():
        with _pg_acquire() as conn:
            _ensure_pg_activation_keys(conn)
            row = conn.execute(
                "SELECT * FROM public.activation_keys WHERE key = %s", (normalized_key,)
            ).fetchone()
        return dict(row) if row else None
    conn = _connect()
    try:
        row = conn.execute(
            "SELECT * FROM activation_keys WHERE key = ?", (normalized_key,)
        ).fetchone()
    finally:
        conn.close()
    return dict(row) if row else None


def _append_activation_audit(*, org_id: str, user_id: str, now: str) -> None:
    """Best-effort audit log, kept outside the redeem transaction."""
    try:
        from operational_store import OperationalStore

        OperationalStore(str(settings.DB_PATH)).append_audit_log(
            {
                "tenant_id": org_id,
                "user_id": user_id,
                "user_role": "admin",
                "action": "org.activated",
                "source": "activation_key",
                "created_at": now,
            }
        )
    except Exception:
        pass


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
    record = _fetch_key_row(str(key or "").strip().upper())
    if record is None:
        return None
    if record.get("redeemed_at"):
        return None  # already redeemed
    return record


def lookup_key(key: str) -> dict[str, Any] | None:
    """Return the activation_keys row regardless of redemption status."""
    return _fetch_key_row(str(key or "").strip().upper())


# ─── Key issuance (CLI-backed, dual sqlite/postgres) ───────────────────────────

def persist_key(
    *,
    key: str,
    tier: str,
    seat_limit: int,
    issued_to_email: str | None,
    issued_by: str,
    issued_at: str,
    notes: str | None = None,
) -> None:
    """Insert a freshly generated key into the control-plane store."""
    if _use_postgres():
        with _pg_acquire() as conn:
            _ensure_pg_activation_keys(conn)
            conn.execute(
                """
                INSERT INTO public.activation_keys
                    (key, tier, seat_limit, issued_to_email, issued_by, issued_at, notes)
                VALUES (%s, %s, %s, %s, %s, %s, %s)
                """,
                (key, tier, seat_limit, issued_to_email, issued_by, issued_at, notes),
            )
        return
    conn = _connect()
    try:
        conn.execute(
            """
            INSERT INTO activation_keys
                (key, tier, seat_limit, issued_to_email, issued_by, issued_at, notes)
            VALUES (?, ?, ?, ?, ?, ?, ?)
            """,
            (key, tier, seat_limit, issued_to_email, issued_by, issued_at, notes),
        )
        conn.commit()
    finally:
        conn.close()


def unredeemed_key_for_email(email: str) -> str | None:
    """Return an existing unredeemed key for this email, if any (idempotency hint)."""
    normalized = str(email or "").strip().lower()
    if not normalized:
        return None
    if _use_postgres():
        with _pg_acquire() as conn:
            _ensure_pg_activation_keys(conn)
            row = conn.execute(
                "SELECT key FROM public.activation_keys WHERE issued_to_email = %s AND redeemed_at IS NULL LIMIT 1",
                (normalized,),
            ).fetchone()
        return str(row["key"]) if row else None
    conn = _connect()
    try:
        row = conn.execute(
            "SELECT key FROM activation_keys WHERE issued_to_email = ? AND redeemed_at IS NULL",
            (normalized,),
        ).fetchone()
        return str(row["key"]) if row else None
    finally:
        conn.close()


def list_all_keys() -> list[dict[str, Any]]:
    """Return all issued keys with redemption status (newest first)."""
    columns = (
        "key, tier, seat_limit, issued_to_email, issued_by, issued_at, "
        "redeemed_by_org_id, redeemed_at, notes"
    )
    if _use_postgres():
        with _pg_acquire() as conn:
            _ensure_pg_activation_keys(conn)
            rows = conn.execute(
                f"SELECT {columns} FROM public.activation_keys ORDER BY issued_at DESC"
            ).fetchall()
        return [dict(r) for r in rows]
    conn = _connect()
    try:
        rows = conn.execute(
            f"SELECT {columns} FROM activation_keys ORDER BY issued_at DESC"
        ).fetchall()
        return [dict(r) for r in rows]
    finally:
        conn.close()


# ─── Key redemption ───────────────────────────────────────────────────────────

def _redeem_key_postgres(
    *,
    normalized_key: str,
    normalized_email: str,
    org_id: str,
    user_id: str,
    now: str,
) -> dict[str, Any]:
    """Postgres redemption — atomic within one pooled transaction.

    Control-plane tables are explicitly schema-qualified (`public.`) so they
    resolve correctly even when the pooled connection has a tenant schema in
    its search_path. The pool commits on clean exit and rolls back on raise.
    """
    with _pg_acquire() as conn:
        _ensure_pg_activation_keys(conn)
        row = conn.execute(
            "SELECT * FROM public.activation_keys WHERE key = %s FOR UPDATE",
            (normalized_key,),
        ).fetchone()
        if row is None:
            raise ValueError("not_found")
        record = dict(row)
        if record.get("redeemed_at"):
            raise ValueError("already_redeemed")
        issued_to = str(record.get("issued_to_email") or "").strip().lower()
        if issued_to and normalized_email and issued_to != normalized_email:
            raise ValueError("email_mismatch")

        tier = str(record["tier"]).lower()
        seat_limit = TIER_SEAT_LIMITS.get(tier, 3)

        conn.execute(
            """
            UPDATE public.activation_keys
            SET redeemed_by_org_id = %s, redeemed_by_user_id = %s, redeemed_at = %s
            WHERE key = %s
            """,
            (org_id, user_id, now, normalized_key),
        )
        conn.execute(
            """
            UPDATE public.orgs
            SET tier = %s, seat_limit = %s, activation_key = %s,
                activated_at = %s, plan = 'active', updated_at = %s
            WHERE org_id = %s
            """,
            (tier, seat_limit, normalized_key, now, now, org_id),
        )
        conn.execute(
            """
            UPDATE public.org_members
            SET role = 'admin'
            WHERE org_id = %s AND user_id = %s AND role = 'trial'
            """,
            (org_id, user_id),
        )
        updated_record = dict(record)
        updated_record.update(
            redeemed_by_org_id=org_id,
            redeemed_by_user_id=user_id,
            redeemed_at=now,
        )

    _append_activation_audit(org_id=org_id, user_id=user_id, now=now)
    try:
        from org_store import org_cache_invalidate
        org_cache_invalidate(org_id)
    except Exception:
        pass
    return updated_record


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

    if _use_postgres():
        return _redeem_key_postgres(
            normalized_key=normalized_key,
            normalized_email=normalized_email,
            org_id=org_id,
            user_id=user_id,
            now=now,
        )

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
