from __future__ import annotations

import re
import sqlite3
import threading
from contextvars import ContextVar, Token
from datetime import datetime, timedelta, timezone
from typing import Any

from config import settings
from observability import utcnow, utcnow_iso
from request_context import get_current_org_id

# ensure_org_tables() runs 30+ ALTER TABLE statements on every call.  Cache the
# result so it only executes once per process — subsequent calls are a no-op.
_tables_ensured = False
_tables_ensure_lock = threading.Lock()

_ORG_SELECT_COLUMNS = """
    org_id, org_name, industry, company_size, country, phone, onboarding_completed_at,
    setup_step, setup_template, setup_updated_at,
    active_import_batch_id, active_sqlite_db_path, active_import_source_path, active_imported_at,
    plan, billing_status, billing_currency,
    stripe_customer_id, stripe_subscription_id, billing_email, plan_updated_at,
    trial_started_at, trial_ends_at, created_at, updated_at,
    discount_code, discount_applied_at, pilot_expires_at, payment_method_added_at,
    vn_company_legal_name, vn_tax_code, vn_tax_address, vn_vat_rate, vn_invoice_email,
    audit_retention_days,
    activation_key, tier, seat_limit, activated_at
"""

_INVITE_TTL_DAYS = 7


def _slugify_org_id(value: str) -> str:
    normalized = re.sub(r"[^a-zA-Z0-9_-]+", "-", str(value or "").strip().lower())
    normalized = normalized.strip("-_")
    return normalized[:63] or "org"


def _normalize_email(value: str) -> str:
    return str(value or "").strip().lower()


def _parse_iso_datetime(value: str | None) -> datetime | None:
    raw = str(value or "").strip()
    if not raw:
        return None
    normalized = raw.replace("Z", "+00:00") if raw.endswith("Z") else raw
    try:
        parsed = datetime.fromisoformat(normalized)
    except ValueError:
        return None
    if parsed.tzinfo is not None:
        parsed = parsed.astimezone(timezone.utc).replace(tzinfo=None)
    return parsed


def invite_expires_at(invited_at: str | None) -> str | None:
    invited_dt = _parse_iso_datetime(invited_at)
    if invited_dt is None:
        return None
    return (invited_dt + timedelta(days=_INVITE_TTL_DAYS)).isoformat() + "Z"


def is_invite_expired(invited_at: str | None) -> bool:
    invited_dt = _parse_iso_datetime(invited_at)
    if invited_dt is None:
        return False
    return invited_dt + timedelta(days=_INVITE_TTL_DAYS) < utcnow()


def derive_org_identity(*, email: str = "", org_name: str = "", org_id: str = "") -> tuple[str, str]:
    resolved_name = str(org_name or "").strip()
    if not resolved_name and email and "@" in email:
        resolved_name = email.split("@", 1)[1].split(".", 1)[0].replace("-", " ").title()
    if not resolved_name:
        resolved_name = "New Workspace"
    resolved_org_id = str(org_id or "").strip() or _slugify_org_id(resolved_name)
    return resolved_org_id, resolved_name


def _normalize_record_values(record: dict[str, Any] | None) -> dict[str, Any] | None:
    if record is None:
        return None
    normalized = dict(record)
    for key, value in list(normalized.items()):
        if hasattr(value, "isoformat"):
            try:
                normalized[key] = value.isoformat()
            except Exception:
                normalized[key] = str(value)
    return normalized


def _sqlite_connect() -> sqlite3.Connection:
    conn = sqlite3.connect(settings.DB_PATH)
    conn.row_factory = sqlite3.Row
    return conn


def _postgres_connect():
    from postgres_pool import acquire

    return acquire(settings.DATABASE_URL)


def ensure_org_tables_sqlite(conn: sqlite3.Connection) -> None:
    conn.execute(
        """
        CREATE TABLE IF NOT EXISTS orgs (
            org_id TEXT PRIMARY KEY,
            org_name TEXT NOT NULL,
            industry TEXT NOT NULL DEFAULT 'heavy_industry',
            company_size TEXT,
            country TEXT,
            phone TEXT,
            onboarding_completed_at TEXT,
            setup_step TEXT,
            setup_template TEXT,
            setup_updated_at TEXT,
            active_import_batch_id TEXT,
            active_sqlite_db_path TEXT,
            active_import_source_path TEXT,
            active_imported_at TEXT,
            plan TEXT NOT NULL DEFAULT 'trial',
            billing_status TEXT NOT NULL DEFAULT 'trialing',
            billing_currency TEXT,
            stripe_customer_id TEXT,
            stripe_subscription_id TEXT,
            billing_email TEXT,
            plan_updated_at TEXT,
            trial_started_at TEXT,
            trial_ends_at TEXT,
            created_at TEXT NOT NULL,
            updated_at TEXT NOT NULL
        )
        """
    )
    conn.execute(
        """
        CREATE TABLE IF NOT EXISTS org_members (
            org_id TEXT NOT NULL,
            user_id TEXT NOT NULL,
            user_email TEXT,
            role TEXT NOT NULL,
            invited_by TEXT,
            invite_token TEXT,
            invited_at TEXT,
            welcome_email_sent_at TEXT,
            joined_at TEXT NOT NULL,
            PRIMARY KEY (org_id, user_id)
        )
        """
    )
    conn.execute("CREATE INDEX IF NOT EXISTS idx_org_members_org_role ON org_members(org_id, role)")
    existing = {str(row[1]) for row in conn.execute("PRAGMA table_info(orgs)").fetchall()}
    for column_name, ddl in {
        "company_size": "TEXT",
        "country": "TEXT",
        "phone": "TEXT",
        "onboarding_completed_at": "TEXT",
        "setup_step": "TEXT",
        "setup_template": "TEXT",
        "setup_updated_at": "TEXT",
        "active_import_batch_id": "TEXT",
        "active_sqlite_db_path": "TEXT",
        "active_import_source_path": "TEXT",
        "active_imported_at": "TEXT",
        "billing_status": "TEXT NOT NULL DEFAULT 'trialing'",
        "billing_currency": "TEXT",
        "stripe_customer_id": "TEXT",
        "stripe_subscription_id": "TEXT",
        "billing_email": "TEXT",
        "plan_updated_at": "TEXT",
        "trial_started_at": "TEXT",
        "discount_code": "TEXT",
        "discount_applied_at": "TEXT",
        "pilot_expires_at": "TEXT",
        "payment_method_added_at": "TEXT",
        "vn_company_legal_name": "TEXT",
        "vn_tax_code": "TEXT",
        "vn_tax_address": "TEXT",
        # vn_vat_rate: REAL fraction (0.10 = 10%) per locked decision 2026-05-16.
        # Legacy INTEGER column migrated to vn_vat_rate_int_legacy by migration 009.
        "vn_vat_rate": "REAL NOT NULL DEFAULT 0.10",
        "vn_invoice_email": "TEXT",
        "audit_retention_days": "INTEGER NOT NULL DEFAULT 90",
        # VAS overlay extension (Phase 2 — migration 008)
        "vsic_code": "TEXT",
        "ke_toan_chuan": "TEXT NOT NULL DEFAULT 'TT200'",
        "fiscal_year_start": "TEXT NOT NULL DEFAULT '01-01'",
        "base_currency": "TEXT NOT NULL DEFAULT 'VND'",
        "loai_hinh_dn": "TEXT",
        # Activation key model — migration 019
        "activation_key": "TEXT",
        "tier": "TEXT",
        "seat_limit": "INTEGER",
        "activated_at": "TEXT",
    }.items():
        if column_name not in existing:
            conn.execute(f"ALTER TABLE orgs ADD COLUMN {column_name} {ddl}")
    member_columns = {str(row[1]) for row in conn.execute("PRAGMA table_info(org_members)").fetchall()}
    if "invite_token" not in member_columns:
        conn.execute("ALTER TABLE org_members ADD COLUMN invite_token TEXT")
    if "invited_at" not in member_columns:
        conn.execute("ALTER TABLE org_members ADD COLUMN invited_at TEXT")
    if "welcome_email_sent_at" not in member_columns:
        conn.execute("ALTER TABLE org_members ADD COLUMN welcome_email_sent_at TEXT")
    if "marketing_opt_in" not in member_columns:
        conn.execute("ALTER TABLE org_members ADD COLUMN marketing_opt_in INTEGER NOT NULL DEFAULT 1")
    conn.execute("CREATE INDEX IF NOT EXISTS idx_org_members_email_user ON org_members(user_email, user_id)")
    conn.execute(
        """
        CREATE TABLE IF NOT EXISTS org_usage_counters (
            org_id TEXT PRIMARY KEY,
            trial_query_count INTEGER NOT NULL DEFAULT 0,
            updated_at TEXT NOT NULL DEFAULT (datetime('now'))
        )
        """
    )


def ensure_org_tables_postgres(conn: Any) -> None:
    conn.execute(
        """
        CREATE TABLE IF NOT EXISTS public.orgs (
            org_id TEXT PRIMARY KEY,
            org_name TEXT NOT NULL,
            industry TEXT NOT NULL DEFAULT 'heavy_industry',
            company_size TEXT,
            country TEXT,
            phone TEXT,
            onboarding_completed_at TIMESTAMPTZ,
            setup_step TEXT,
            setup_template TEXT,
            setup_updated_at TIMESTAMPTZ,
            active_import_batch_id TEXT,
            active_sqlite_db_path TEXT,
            active_import_source_path TEXT,
            active_imported_at TIMESTAMPTZ,
            plan TEXT NOT NULL DEFAULT 'trial',
            billing_status TEXT NOT NULL DEFAULT 'trialing',
            billing_currency TEXT,
            stripe_customer_id TEXT,
            stripe_subscription_id TEXT,
            billing_email TEXT,
            plan_updated_at TIMESTAMPTZ,
            trial_started_at TIMESTAMPTZ,
            trial_ends_at TIMESTAMPTZ,
            created_at TIMESTAMPTZ NOT NULL DEFAULT now(),
            updated_at TIMESTAMPTZ NOT NULL DEFAULT now()
        )
        """
    )
    conn.execute("ALTER TABLE public.orgs ADD COLUMN IF NOT EXISTS company_size TEXT")
    conn.execute("ALTER TABLE public.orgs ADD COLUMN IF NOT EXISTS country TEXT")
    conn.execute("ALTER TABLE public.orgs ADD COLUMN IF NOT EXISTS phone TEXT")
    conn.execute("ALTER TABLE public.orgs ADD COLUMN IF NOT EXISTS onboarding_completed_at TIMESTAMPTZ")
    conn.execute("ALTER TABLE public.orgs ADD COLUMN IF NOT EXISTS setup_step TEXT")
    conn.execute("ALTER TABLE public.orgs ADD COLUMN IF NOT EXISTS setup_template TEXT")
    conn.execute("ALTER TABLE public.orgs ADD COLUMN IF NOT EXISTS setup_updated_at TIMESTAMPTZ")
    conn.execute("ALTER TABLE public.orgs ADD COLUMN IF NOT EXISTS active_import_batch_id TEXT")
    conn.execute("ALTER TABLE public.orgs ADD COLUMN IF NOT EXISTS active_sqlite_db_path TEXT")
    conn.execute("ALTER TABLE public.orgs ADD COLUMN IF NOT EXISTS active_import_source_path TEXT")
    conn.execute("ALTER TABLE public.orgs ADD COLUMN IF NOT EXISTS active_imported_at TIMESTAMPTZ")
    conn.execute("ALTER TABLE public.orgs ADD COLUMN IF NOT EXISTS billing_status TEXT NOT NULL DEFAULT 'trialing'")
    conn.execute("ALTER TABLE public.orgs ADD COLUMN IF NOT EXISTS billing_currency TEXT")
    conn.execute("ALTER TABLE public.orgs ADD COLUMN IF NOT EXISTS stripe_customer_id TEXT")
    conn.execute("ALTER TABLE public.orgs ADD COLUMN IF NOT EXISTS stripe_subscription_id TEXT")
    conn.execute("ALTER TABLE public.orgs ADD COLUMN IF NOT EXISTS billing_email TEXT")
    conn.execute("ALTER TABLE public.orgs ADD COLUMN IF NOT EXISTS plan_updated_at TIMESTAMPTZ")
    conn.execute("ALTER TABLE public.orgs ADD COLUMN IF NOT EXISTS trial_started_at TIMESTAMPTZ")
    conn.execute("ALTER TABLE public.orgs ADD COLUMN IF NOT EXISTS discount_code TEXT")
    conn.execute("ALTER TABLE public.orgs ADD COLUMN IF NOT EXISTS discount_applied_at TIMESTAMPTZ")
    conn.execute("ALTER TABLE public.orgs ADD COLUMN IF NOT EXISTS pilot_expires_at TIMESTAMPTZ")
    conn.execute("ALTER TABLE public.orgs ADD COLUMN IF NOT EXISTS payment_method_added_at TIMESTAMPTZ")
    conn.execute("ALTER TABLE public.orgs ADD COLUMN IF NOT EXISTS vn_company_legal_name TEXT")
    conn.execute("ALTER TABLE public.orgs ADD COLUMN IF NOT EXISTS vn_tax_code TEXT")
    conn.execute("ALTER TABLE public.orgs ADD COLUMN IF NOT EXISTS vn_tax_address TEXT")
    # vn_vat_rate: REAL fraction (0.10 = 10%) per locked decision 2026-05-16.
    conn.execute("ALTER TABLE public.orgs ADD COLUMN IF NOT EXISTS vn_vat_rate DOUBLE PRECISION DEFAULT 0.10")
    conn.execute("ALTER TABLE public.orgs ADD COLUMN IF NOT EXISTS vn_invoice_email TEXT")
    conn.execute("ALTER TABLE public.orgs ADD COLUMN IF NOT EXISTS audit_retention_days INTEGER NOT NULL DEFAULT 90")
    # VAS overlay extension (Phase 2)
    conn.execute("ALTER TABLE public.orgs ADD COLUMN IF NOT EXISTS vsic_code TEXT")
    conn.execute("ALTER TABLE public.orgs ADD COLUMN IF NOT EXISTS ke_toan_chuan TEXT NOT NULL DEFAULT 'TT200'")
    conn.execute("ALTER TABLE public.orgs ADD COLUMN IF NOT EXISTS fiscal_year_start TEXT NOT NULL DEFAULT '01-01'")
    conn.execute("ALTER TABLE public.orgs ADD COLUMN IF NOT EXISTS base_currency TEXT NOT NULL DEFAULT 'VND'")
    conn.execute("ALTER TABLE public.orgs ADD COLUMN IF NOT EXISTS loai_hinh_dn TEXT")
    # Activation key model (ADR-017) — migration 019
    conn.execute("ALTER TABLE public.orgs ADD COLUMN IF NOT EXISTS activation_key TEXT")
    conn.execute("ALTER TABLE public.orgs ADD COLUMN IF NOT EXISTS tier TEXT")
    conn.execute("ALTER TABLE public.orgs ADD COLUMN IF NOT EXISTS seat_limit INTEGER")
    conn.execute("ALTER TABLE public.orgs ADD COLUMN IF NOT EXISTS activated_at TIMESTAMPTZ")
    conn.execute(
        """
        CREATE TABLE IF NOT EXISTS public.org_members (
            org_id TEXT NOT NULL REFERENCES public.orgs(org_id) ON DELETE CASCADE,
            user_id TEXT NOT NULL,
            user_email TEXT,
            role TEXT NOT NULL,
            invited_by TEXT,
            invite_token TEXT,
            invited_at TIMESTAMPTZ,
            welcome_email_sent_at TIMESTAMPTZ,
            joined_at TIMESTAMPTZ NOT NULL DEFAULT now(),
            PRIMARY KEY (org_id, user_id)
        )
        """
    )
    conn.execute("ALTER TABLE public.org_members ADD COLUMN IF NOT EXISTS invite_token TEXT")
    conn.execute("ALTER TABLE public.org_members ADD COLUMN IF NOT EXISTS invited_at TIMESTAMPTZ")
    conn.execute("ALTER TABLE public.org_members ADD COLUMN IF NOT EXISTS welcome_email_sent_at TIMESTAMPTZ")
    # marketing_opt_in: INTEGER 0/1 (matches SQLite + the `= 1` reader check in
    # jobs/email_lifecycle.py). Was absent from Postgres org_members entirely, so
    # the unsubscribe write silently never persisted on prod. Durability fix —
    # see docs/audit/durability-class-sweep-2026-07-02.md.
    conn.execute("ALTER TABLE public.org_members ADD COLUMN IF NOT EXISTS marketing_opt_in INTEGER NOT NULL DEFAULT 1")
    conn.execute("CREATE INDEX IF NOT EXISTS idx_org_members_org_role ON public.org_members(org_id, role)")
    conn.execute("CREATE INDEX IF NOT EXISTS idx_org_members_email_user ON public.org_members(user_email, user_id)")
    conn.execute(
        """
        CREATE TABLE IF NOT EXISTS public.org_usage_counters (
            org_id TEXT PRIMARY KEY REFERENCES public.orgs(org_id) ON DELETE CASCADE,
            trial_query_count INTEGER NOT NULL DEFAULT 0,
            updated_at TIMESTAMPTZ NOT NULL DEFAULT now()
        )
        """
    )


def ensure_org_tables() -> None:
    if str(settings.DATA_CONNECTOR or "").strip().lower() == "postgres":
        # Cache the migration for Postgres — ensure_org_tables_postgres runs
        # 30+ ALTER TABLE statements; running it on every request blocks the
        # async event loop and exhausts the connection pool on startup.
        global _tables_ensured
        if not _tables_ensured:
            with _tables_ensure_lock:
                if not _tables_ensured:  # double-checked locking
                    with _postgres_connect() as conn:
                        ensure_org_tables_postgres(conn)
                    _tables_ensured = True
        return
    # SQLite: each test (and each dev restart) may use a different DB file,
    # so we always run. CREATE TABLE IF NOT EXISTS is fast with no network I/O.
    conn = _sqlite_connect()
    try:
        ensure_org_tables_sqlite(conn)
        conn.commit()
    finally:
        conn.close()


def create_org_with_admin(
    *,
    user_id: str,
    user_email: str = "",
    org_id: str = "",
    org_name: str = "",
    industry: str | None = "heavy_industry",
    role: str = "admin",
    plan: str = "trial",
) -> dict[str, Any]:
    ensure_org_tables()
    resolved_org_id, resolved_org_name = derive_org_identity(email=user_email, org_name=org_name, org_id=org_id)
    resolved_industry = str(industry or "").strip()
    trial_ends_at = utcnow() + timedelta(days=int(settings.BILLING_TRIAL_DAYS or 14))
    trial_started_at = utcnow_iso()

    if str(settings.DATA_CONNECTOR or "").strip().lower() == "postgres":
        from tenant_provisioner import provision_tenant

        # Trial orgs query the shared read-only demo dataset, not a per-tenant
        # Postgres schema — so skip provisioning for them. This also avoids a
        # hard dependency on templates/ being present in the deployed image for
        # the trial signup path.
        is_trial = (
            str(role or "").strip().lower() == "trial"
            or str(plan or "").strip().lower() == "trial"
        )
        if resolved_industry and not is_trial:
            provision_tenant(resolved_org_id, industry=resolved_industry)
        with _postgres_connect() as conn:
            ensure_org_tables_postgres(conn)
            conn.execute(
                """
                INSERT INTO public.orgs (org_id, org_name, industry, plan, trial_started_at, trial_ends_at, created_at, updated_at)
                VALUES (%s, %s, %s, %s, %s, %s, now(), now())
                ON CONFLICT (org_id)
                DO UPDATE SET org_name = EXCLUDED.org_name,
                              industry = EXCLUDED.industry,
                              plan = EXCLUDED.plan,
                              billing_status = 'trialing',
                              trial_started_at = EXCLUDED.trial_started_at,
                              trial_ends_at = EXCLUDED.trial_ends_at,
                              updated_at = now()
                """,
                (
                    resolved_org_id,
                    resolved_org_name,
                    resolved_industry,
                    plan,
                    trial_started_at,
                    trial_ends_at.isoformat(),
                ),
            )
            conn.execute(
                """
                INSERT INTO public.org_members (org_id, user_id, user_email, role, invited_by, joined_at)
                VALUES (%s, %s, %s, %s, %s, now())
                ON CONFLICT (org_id, user_id)
                DO UPDATE SET user_email = EXCLUDED.user_email, role = EXCLUDED.role
                """,
                (resolved_org_id, user_id, user_email or None, role, user_id),
            )
    else:
        conn = _sqlite_connect()
        try:
            ensure_org_tables_sqlite(conn)
            now = utcnow_iso()
            conn.execute(
                """
                INSERT INTO orgs (org_id, org_name, industry, plan, billing_status, trial_started_at, trial_ends_at, created_at, updated_at)
                VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?)
                ON CONFLICT(org_id)
                DO UPDATE SET org_name = excluded.org_name,
                              industry = excluded.industry,
                              plan = excluded.plan,
                              billing_status = excluded.billing_status,
                              trial_started_at = excluded.trial_started_at,
                              trial_ends_at = excluded.trial_ends_at,
                              updated_at = excluded.updated_at
                """,
                (
                    resolved_org_id,
                    resolved_org_name,
                    resolved_industry,
                    plan,
                    "trialing",
                    trial_started_at,
                    trial_ends_at.isoformat(),
                    now,
                    now,
                ),
            )
            conn.execute(
                """
                INSERT INTO org_members (org_id, user_id, user_email, role, invited_by, joined_at)
                VALUES (?, ?, ?, ?, ?, ?)
                ON CONFLICT(org_id, user_id)
                DO UPDATE SET user_email = excluded.user_email, role = excluded.role
                """,
                (resolved_org_id, user_id, user_email or None, role, user_id, now),
            )
            conn.commit()
        finally:
            conn.close()

    return get_org(resolved_org_id) or {
        "org_id": resolved_org_id,
        "org_name": resolved_org_name,
        "industry": resolved_industry,
        "plan": plan,
        "trial_started_at": trial_started_at,
        "trial_ends_at": trial_ends_at.isoformat(),
    }


# Request-scoped org cache.
#
# get_org() is called 4-5×/request (template, plan, limits, …). We collapse those
# into one DB read PER REQUEST. The cache lives only for the duration of a single
# request (begin/end wired in main.py's request-context middleware) via a
# ContextVar that defaults to None. Outside a request (tests, scripts, background
# jobs) the var is None → no caching → always fresh. This is the key property:
# there is NO cross-request staleness, so no time-based TTL and no fragile
# per-mutation-path invalidation are required for correctness. (A time-based
# 30s + manual-invalidate cache was tried twice and kept missing mutation paths
# → stale template/trial data.)
#
# trial_query_count is NEVER cached (it changes per query) — always fetched fresh.
_request_org_cache: ContextVar[dict[str, dict[str, Any]] | None] = ContextVar(
    "request_org_cache", default=None
)


def begin_request_org_cache() -> "Token[dict[str, dict[str, Any]] | None]":
    """Start a per-request org cache. Call once at request start; pass the token
    to end_request_org_cache() in a finally."""
    return _request_org_cache.set({})


def end_request_org_cache(token: "Token[dict[str, dict[str, Any]] | None]") -> None:
    _request_org_cache.reset(token)


def org_cache_invalidate(org_id: str) -> None:
    """Drop org_id from the current request's cache.

    With a request-scoped cache this only matters within a single request (a
    mutation followed by a re-read in the SAME request). A missed call is bounded
    to one request — the next request always reads fresh — unlike the previous
    cross-request cache where a miss meant up to 30s of stale data. Mutators still
    call this for within-request correctness.
    """
    rc = _request_org_cache.get()
    if rc is not None:
        rc.pop(org_id, None)


def get_org(org_id: str | None = None, *, include_trial_count: bool = True) -> dict[str, Any] | None:
    """Return the org record. trial_query_count is a dynamic field fetched fresh
    by default. Callers that only need static fields (e.g. industry/plan, like
    get_current_org_template which runs ~8×/request) should pass
    include_trial_count=False to skip a redundant per-call DB round-trip."""
    resolved_org_id = str(org_id or get_current_org_id() or "").strip() or "default"

    # Fast path: request-scoped cache (None outside a request → no caching).
    # trial_query_count is NOT cached (dynamic) — fetched fresh only when requested.
    rc = _request_org_cache.get()
    if rc is not None and resolved_org_id in rc:
        cached = dict(rc[resolved_org_id])
        if include_trial_count:
            cached["trial_query_count"] = get_trial_query_count(resolved_org_id)
        return cached

    ensure_org_tables()
    result: dict[str, Any] | None = None
    if str(settings.DATA_CONNECTOR or "").strip().lower() == "postgres":
        with _postgres_connect() as conn:
            row = conn.execute(
                f"""
                SELECT {_ORG_SELECT_COLUMNS}
                FROM public.orgs
                WHERE org_id = %s
                """,
                (resolved_org_id,),
            ).fetchone()
            result = dict(row) if row else None
    else:
        conn = _sqlite_connect()
        try:
            row = conn.execute(
                f"""
                SELECT {_ORG_SELECT_COLUMNS}
                FROM orgs
                WHERE org_id = ?
                """,
                (resolved_org_id,),
            ).fetchone()
            result = dict(row) if row else None
        finally:
            conn.close()
    if result is not None:
        result = _normalize_record_values(result)
        # Store in the request cache WITHOUT trial_query_count (dynamic field).
        rc = _request_org_cache.get()
        if rc is not None:
            rc[resolved_org_id] = {k: v for k, v in result.items() if k != "trial_query_count"}
        if include_trial_count:
            result["trial_query_count"] = get_trial_query_count(resolved_org_id)
    return result


def set_marketing_opt_in(org_id: str, user_id: str, opt_in: bool) -> int:
    """Set org_members.marketing_opt_in for one member; return rows updated (0 if
    the org/user pair does not exist). Durable on both connectors — writes to
    public.org_members on Postgres, fixing the SQLite-only unsubscribe write that
    never persisted on prod. See docs/audit/durability-class-sweep-2026-07-02.md."""
    ensure_org_tables()
    value = 1 if opt_in else 0
    safe_org = str(org_id or "").strip()
    safe_user = str(user_id or "").strip()
    if str(settings.DATA_CONNECTOR or "").strip().lower() == "postgres":
        with _postgres_connect() as conn:
            cur = conn.execute(
                """
                UPDATE public.org_members
                SET marketing_opt_in = %s
                WHERE user_id = %s AND org_id = %s
                """,
                (value, safe_user, safe_org),
            )
            rows = getattr(cur, "rowcount", 0)
    else:
        conn = _sqlite_connect()
        try:
            ensure_org_tables_sqlite(conn)
            cur = conn.execute(
                """
                UPDATE org_members
                SET marketing_opt_in = ?
                WHERE user_id = ? AND org_id = ?
                """,
                (value, safe_user, safe_org),
            )
            rows = getattr(cur, "rowcount", 0)
            conn.commit()
        finally:
            conn.close()
    return int(rows or 0)


def get_org_membership_by_user(user_id: str) -> dict[str, Any] | None:
    resolved_user_id = _normalize_email(user_id) or str(user_id or "").strip()
    if not resolved_user_id:
        return None
    ensure_org_tables()
    if str(settings.DATA_CONNECTOR or "").strip().lower() == "postgres":
        with _postgres_connect() as conn:
            row = conn.execute(
                """
                SELECT org_id, user_id, user_email, role, invited_by, invite_token, invited_at, joined_at, welcome_email_sent_at
                FROM public.org_members
                WHERE LOWER(COALESCE(user_id, '')) = LOWER(%s)
                   OR LOWER(COALESCE(user_email, '')) = LOWER(%s)
                ORDER BY joined_at ASC
                LIMIT 1
                """,
                (resolved_user_id, resolved_user_id),
            ).fetchone()
            return _normalize_record_values(dict(row)) if row else None
    conn = _sqlite_connect()
    try:
        row = conn.execute(
            """
            SELECT org_id, user_id, user_email, role, invited_by, invite_token, invited_at, joined_at, welcome_email_sent_at
            FROM org_members
            WHERE LOWER(COALESCE(user_id, '')) = LOWER(?)
               OR LOWER(COALESCE(user_email, '')) = LOWER(?)
            ORDER BY joined_at ASC
            LIMIT 1
            """,
            (resolved_user_id, resolved_user_id),
        ).fetchone()
        return _normalize_record_values(dict(row)) if row else None
    finally:
        conn.close()


def list_org_members(org_id: str | None = None) -> list[dict[str, Any]]:
    resolved_org_id = str(org_id or get_current_org_id() or "").strip() or "default"
    ensure_org_tables()
    if str(settings.DATA_CONNECTOR or "").strip().lower() == "postgres":
        with _postgres_connect() as conn:
            rows = conn.execute(
                """
                SELECT org_id, user_id, user_email, role, invited_by, invite_token, invited_at, joined_at, welcome_email_sent_at
                FROM public.org_members
                WHERE org_id = %s
                ORDER BY joined_at ASC
                """,
                (resolved_org_id,),
            ).fetchall()
            return [_normalize_record_values(dict(row)) or {} for row in rows]
    conn = _sqlite_connect()
    try:
        rows = conn.execute(
            """
            SELECT org_id, user_id, user_email, role, invited_by, invite_token, invited_at, joined_at, welcome_email_sent_at
            FROM org_members
            WHERE org_id = ?
            ORDER BY joined_at ASC
            """,
            (resolved_org_id,),
        ).fetchall()
        return [_normalize_record_values(dict(row)) or {} for row in rows]
    finally:
        conn.close()


def invite_org_member(
    *,
    org_id: str,
    email: str,
    role: str = "viewer",
    invited_by: str = "",
    invite_token: str,
) -> dict[str, Any]:
    ensure_org_tables()
    normalized_email = _normalize_email(email)
    if not normalized_email:
        raise ValueError("Invite email is required")

    existing_membership = get_org_membership_by_user(normalized_email)
    if existing_membership and str(existing_membership.get("org_id") or "") != org_id:
        existing_role = str(existing_membership.get("role") or "").strip().lower()
        if existing_membership.get("invite_token") or existing_role != "trial":
            raise ValueError("User already belongs to another organization")
    if existing_membership and str(existing_membership.get("org_id") or "") == org_id and not existing_membership.get("invite_token"):
        raise ValueError("Member already exists in this organization")

    invited_at = utcnow_iso()
    if str(settings.DATA_CONNECTOR or "").strip().lower() == "postgres":
        with _postgres_connect() as conn:
            ensure_org_tables_postgres(conn)
            conn.execute(
                """
                INSERT INTO public.org_members (
                    org_id, user_id, user_email, role, invited_by, invite_token, invited_at, joined_at
                )
                VALUES (%s, %s, %s, %s, %s, %s, %s, now())
                ON CONFLICT (org_id, user_id)
                DO UPDATE SET user_email = EXCLUDED.user_email,
                              role = EXCLUDED.role,
                              invited_by = EXCLUDED.invited_by,
                              invite_token = EXCLUDED.invite_token,
                              invited_at = EXCLUDED.invited_at
                """,
                (org_id, normalized_email, normalized_email, role, invited_by or None, invite_token, invited_at),
            )
    else:
        conn = _sqlite_connect()
        try:
            ensure_org_tables_sqlite(conn)
            conn.execute(
                """
                INSERT INTO org_members (
                    org_id, user_id, user_email, role, invited_by, invite_token, invited_at, joined_at
                )
                VALUES (?, ?, ?, ?, ?, ?, ?, ?)
                ON CONFLICT(org_id, user_id)
                DO UPDATE SET user_email = excluded.user_email,
                              role = excluded.role,
                              invited_by = excluded.invited_by,
                              invite_token = excluded.invite_token,
                              invited_at = excluded.invited_at
                """,
                (org_id, normalized_email, normalized_email, role, invited_by or None, invite_token, invited_at, invited_at),
            )
            conn.commit()
        finally:
            conn.close()
    return get_org_member(org_id=org_id, user_id=normalized_email) or {
        "org_id": org_id,
        "user_id": normalized_email,
        "user_email": normalized_email,
        "role": role,
        "invited_by": invited_by or None,
        "invite_token": invite_token,
        "invited_at": invited_at,
        "joined_at": invited_at,
    }


def _user_lookup_values(user_id: str = "", user_email: str = "") -> list[str]:
    values: list[str] = []
    for raw in (user_id, user_email):
        normalized = _normalize_email(raw) or str(raw or "").strip().lower()
        if normalized and normalized not in values:
            values.append(normalized)
    return values


def get_pending_invites_for_user(user_id: str = "", user_email: str = "") -> list[dict[str, Any]]:
    """Return non-claimed pending invite rows that match the user's id or email."""
    identifiers = _user_lookup_values(user_id, user_email)
    if not identifiers:
        return []

    ensure_org_tables()
    if str(settings.DATA_CONNECTOR or "").strip().lower() == "postgres":
        placeholders = ", ".join(["%s"] * len(identifiers))
        with _postgres_connect() as conn:
            rows = conn.execute(
                f"""
                SELECT org_id, user_id, user_email, role, invited_by, invite_token, invited_at, joined_at, welcome_email_sent_at
                FROM public.org_members
                WHERE (
                    LOWER(COALESCE(user_id, '')) IN ({placeholders})
                    OR LOWER(COALESCE(user_email, '')) IN ({placeholders})
                )
                  AND invite_token IS NOT NULL AND invite_token <> ''
                ORDER BY invited_at DESC
                """,
                tuple(identifiers + identifiers),
            ).fetchall()
            return [_normalize_record_values(dict(row)) for row in rows]

    conn = _sqlite_connect()
    try:
        placeholders = ", ".join(["?"] * len(identifiers))
        rows = conn.execute(
            f"""
            SELECT org_id, user_id, user_email, role, invited_by, invite_token, invited_at, joined_at, welcome_email_sent_at
            FROM org_members
            WHERE (
                LOWER(COALESCE(user_id, '')) IN ({placeholders})
                OR LOWER(COALESCE(user_email, '')) IN ({placeholders})
            )
              AND invite_token IS NOT NULL AND invite_token <> ''
            ORDER BY invited_at DESC
            """,
            tuple(identifiers + identifiers),
        ).fetchall()
        return [_normalize_record_values(dict(row)) for row in rows]
    finally:
        conn.close()


def accept_org_invite(*, user_id: str, user_email: str = "", target_org_id: str) -> dict[str, Any]:
    """Accept a cross-org invite for an existing trial user or a pending-only user."""
    identifiers = _user_lookup_values(user_id, user_email)
    if not identifiers:
        raise ValueError("Authentication required")

    resolved_user_id = str(user_id or "").strip() or identifiers[0]
    resolved_email = _normalize_email(user_email) or next((item for item in identifiers if "@" in item), "")
    joined_at = utcnow_iso()

    ensure_org_tables()
    if str(settings.DATA_CONNECTOR or "").strip().lower() == "postgres":
        placeholders = ", ".join(["%s"] * len(identifiers))
        with _postgres_connect() as conn:
            with conn.transaction():
                invite = conn.execute(
                    f"""
                    SELECT org_id, user_id, user_email, role, invited_by, invite_token, invited_at, joined_at, welcome_email_sent_at
                    FROM public.org_members
                    WHERE org_id = %s
                      AND (
                        LOWER(COALESCE(user_id, '')) IN ({placeholders})
                        OR LOWER(COALESCE(user_email, '')) IN ({placeholders})
                      )
                      AND invite_token IS NOT NULL AND invite_token <> ''
                    ORDER BY invited_at DESC
                    LIMIT 1
                    """,
                    tuple([target_org_id] + identifiers + identifiers),
                ).fetchone()
                if not invite:
                    raise ValueError("No pending invite found for this organization")
                invite = _normalize_record_values(dict(invite))
                if is_invite_expired(str(invite.get("invited_at") or "")):
                    raise ValueError("Invite expired, ask admin to resend")

                current = conn.execute(
                    f"""
                    SELECT org_id, user_id, user_email, role, invited_by, invite_token, invited_at, joined_at, welcome_email_sent_at
                    FROM public.org_members
                    WHERE org_id <> %s
                      AND (
                        LOWER(COALESCE(user_id, '')) IN ({placeholders})
                        OR LOWER(COALESCE(user_email, '')) IN ({placeholders})
                      )
                      AND (invite_token IS NULL OR invite_token = '')
                    ORDER BY joined_at ASC
                    LIMIT 1
                    """,
                    tuple([target_org_id] + identifiers + identifiers),
                ).fetchone()
                if current:
                    current = _normalize_record_values(dict(current))
                    if str(current.get("role") or "").strip().lower() != "trial":
                        raise ValueError("User already belongs to another organization")

                invite_user_id = str(invite.get("user_id") or "").strip()
                conn.execute(
                    """
                    UPDATE public.org_members
                    SET user_id = %s,
                        user_email = %s,
                        invite_token = NULL,
                        joined_at = %s
                    WHERE org_id = %s AND user_id = %s
                    """,
                    (resolved_user_id, resolved_email or None, joined_at, target_org_id, invite_user_id),
                )
                if current:
                    conn.execute(
                        "DELETE FROM public.org_members WHERE org_id = %s AND user_id = %s",
                        (str(current.get("org_id") or ""), str(current.get("user_id") or "")),
                    )
        return get_org_member(org_id=target_org_id, user_id=resolved_user_id) or {
            "org_id": target_org_id,
            "user_id": resolved_user_id,
            "user_email": resolved_email,
            "role": "viewer",
            "joined_at": joined_at,
        }

    conn = _sqlite_connect()
    try:
        placeholders = ", ".join(["?"] * len(identifiers))
        conn.execute("BEGIN")
        invite = conn.execute(
            f"""
            SELECT org_id, user_id, user_email, role, invited_by, invite_token, invited_at, joined_at, welcome_email_sent_at
            FROM org_members
            WHERE org_id = ?
              AND (
                LOWER(COALESCE(user_id, '')) IN ({placeholders})
                OR LOWER(COALESCE(user_email, '')) IN ({placeholders})
              )
              AND invite_token IS NOT NULL AND invite_token <> ''
            ORDER BY invited_at DESC
            LIMIT 1
            """,
            tuple([target_org_id] + identifiers + identifiers),
        ).fetchone()
        if not invite:
            raise ValueError("No pending invite found for this organization")
        invite = _normalize_record_values(dict(invite))
        if is_invite_expired(str(invite.get("invited_at") or "")):
            raise ValueError("Invite expired, ask admin to resend")

        current = conn.execute(
            f"""
            SELECT org_id, user_id, user_email, role, invited_by, invite_token, invited_at, joined_at, welcome_email_sent_at
            FROM org_members
            WHERE org_id <> ?
              AND (
                LOWER(COALESCE(user_id, '')) IN ({placeholders})
                OR LOWER(COALESCE(user_email, '')) IN ({placeholders})
              )
              AND (invite_token IS NULL OR invite_token = '')
            ORDER BY joined_at ASC
            LIMIT 1
            """,
            tuple([target_org_id] + identifiers + identifiers),
        ).fetchone()
        if current:
            current = _normalize_record_values(dict(current))
            if str(current.get("role") or "").strip().lower() != "trial":
                raise ValueError("User already belongs to another organization")

        invite_user_id = str(invite.get("user_id") or "").strip()
        conn.execute(
            """
            UPDATE org_members
            SET user_id = ?,
                user_email = ?,
                invite_token = NULL,
                joined_at = ?
            WHERE org_id = ? AND user_id = ?
            """,
            (resolved_user_id, resolved_email or None, joined_at, target_org_id, invite_user_id),
        )
        if current:
            conn.execute(
                "DELETE FROM org_members WHERE org_id = ? AND user_id = ?",
                (str(current.get("org_id") or ""), str(current.get("user_id") or "")),
            )
        conn.commit()
    except Exception:
        conn.rollback()
        raise
    finally:
        conn.close()

    return get_org_member(org_id=target_org_id, user_id=resolved_user_id) or {
        "org_id": target_org_id,
        "user_id": resolved_user_id,
        "user_email": resolved_email,
        "role": "viewer",
        "joined_at": joined_at,
    }


def decline_org_invite(*, user_id: str, user_email: str = "", target_org_id: str) -> bool:
    identifiers = _user_lookup_values(user_id, user_email)
    if not identifiers:
        raise ValueError("Authentication required")

    ensure_org_tables()
    if str(settings.DATA_CONNECTOR or "").strip().lower() == "postgres":
        placeholders = ", ".join(["%s"] * len(identifiers))
        with _postgres_connect() as conn:
            cursor = conn.execute(
                f"""
                DELETE FROM public.org_members
                WHERE org_id = %s
                  AND (
                    LOWER(COALESCE(user_id, '')) IN ({placeholders})
                    OR LOWER(COALESCE(user_email, '')) IN ({placeholders})
                  )
                  AND invite_token IS NOT NULL AND invite_token <> ''
                """,
                tuple([target_org_id] + identifiers + identifiers),
            )
            if int(cursor.rowcount or 0) <= 0:
                raise ValueError("No pending invite found for this organization")
            return True

    conn = _sqlite_connect()
    try:
        placeholders = ", ".join(["?"] * len(identifiers))
        cursor = conn.execute(
            f"""
            DELETE FROM org_members
            WHERE org_id = ?
              AND (
                LOWER(COALESCE(user_id, '')) IN ({placeholders})
                OR LOWER(COALESCE(user_email, '')) IN ({placeholders})
              )
              AND invite_token IS NOT NULL AND invite_token <> ''
            """,
            tuple([target_org_id] + identifiers + identifiers),
        )
        conn.commit()
        if int(cursor.rowcount or 0) <= 0:
            raise ValueError("No pending invite found for this organization")
        return True
    finally:
        conn.close()


def claim_org_invite(*, user_id: str, user_email: str = "") -> tuple[dict[str, Any] | None, bool]:
    resolved_user_id = _normalize_email(user_id) or str(user_id or "").strip()
    resolved_user_email = _normalize_email(user_email)
    membership = get_org_membership_by_user(resolved_user_id or resolved_user_email)
    if membership is None and resolved_user_email and resolved_user_email != resolved_user_id:
        membership = get_org_membership_by_user(resolved_user_email)
    if not membership:
        return None, False

    invite_token = str(membership.get("invite_token") or "").strip()
    if not invite_token:
        return membership, False
    if is_invite_expired(str(membership.get("invited_at") or "")):
        raise ValueError("Invite expired, ask admin to resend")

    resolved_email = resolved_user_email or _normalize_email(str(membership.get("user_email") or membership.get("user_id") or ""))
    joined_at = utcnow_iso()
    org_id = str(membership.get("org_id") or "default")
    member_user_id = str(membership.get("user_id") or resolved_user_id or resolved_email).strip()

    if str(settings.DATA_CONNECTOR or "").strip().lower() == "postgres":
        with _postgres_connect() as conn:
            conn.execute(
                """
                UPDATE public.org_members
                SET user_email = %s,
                    invite_token = NULL,
                    joined_at = %s
                WHERE org_id = %s AND user_id = %s
                """,
                (resolved_email or None, joined_at, org_id, member_user_id),
            )
    else:
        conn = _sqlite_connect()
        try:
            conn.execute(
                """
                UPDATE org_members
                SET user_email = ?,
                    invite_token = NULL,
                    joined_at = ?
                WHERE org_id = ? AND user_id = ?
                """,
                (resolved_email or None, joined_at, org_id, member_user_id),
            )
            conn.commit()
        finally:
            conn.close()

    return get_org_member(org_id=org_id, user_id=member_user_id), True


def add_org_member(
    *,
    org_id: str,
    user_id: str,
    user_email: str = "",
    role: str = "viewer",
    invited_by: str = "",
) -> dict[str, Any]:
    ensure_org_tables()
    joined_at = utcnow_iso()
    if str(settings.DATA_CONNECTOR or "").strip().lower() == "postgres":
        with _postgres_connect() as conn:
            ensure_org_tables_postgres(conn)
            conn.execute(
                """
                INSERT INTO public.org_members (org_id, user_id, user_email, role, invited_by, invite_token, joined_at)
                VALUES (%s, %s, %s, %s, %s, NULL, now())
                ON CONFLICT (org_id, user_id)
                DO UPDATE SET user_email = EXCLUDED.user_email,
                              role = EXCLUDED.role,
                              invited_by = EXCLUDED.invited_by,
                              invite_token = NULL
                """,
                (org_id, user_id, user_email or None, role, invited_by or None),
            )
    else:
        conn = _sqlite_connect()
        try:
            ensure_org_tables_sqlite(conn)
            conn.execute(
                """
                INSERT INTO org_members (org_id, user_id, user_email, role, invited_by, invite_token, joined_at)
                VALUES (?, ?, ?, ?, ?, NULL, ?)
                ON CONFLICT(org_id, user_id)
                DO UPDATE SET user_email = excluded.user_email,
                              role = excluded.role,
                              invited_by = excluded.invited_by,
                              invite_token = NULL
                """,
                (org_id, user_id, user_email or None, role, invited_by or None, joined_at),
            )
            conn.commit()
        finally:
            conn.close()
    members = list_org_members(org_id)
    return next((member for member in members if member["user_id"] == user_id), {
        "org_id": org_id,
        "user_id": user_id,
        "user_email": user_email or None,
        "role": role,
        "invited_by": invited_by or None,
        "joined_at": joined_at,
    })


def update_org_profile(
    *,
    org_id: str,
    org_name: str | None = None,
    industry: str | None = None,
    company_size: str | None = None,
    country: str | None = None,
    phone: str | None = None,
    onboarding_completed: bool | None = None,
) -> dict[str, Any] | None:
    ensure_org_tables()
    org_cache_invalidate(org_id)
    values = {
        "org_name": org_name,
        "industry": industry,
        "company_size": company_size,
        "country": country,
        "phone": phone,
    }
    if str(settings.DATA_CONNECTOR or "").strip().lower() == "postgres":
        assignments = []
        params: list[Any] = []
        for key, value in values.items():
            if value is None or value == "":
                continue
            assignments.append(f"{key} = %s")
            params.append(value)
        if onboarding_completed is True:
            assignments.append("onboarding_completed_at = now()")
        if not assignments:
            return get_org(org_id)
        assignments.append("updated_at = now()")
        params.append(org_id)
        with _postgres_connect() as conn:
            conn.execute(
                f"UPDATE public.orgs SET {', '.join(assignments)} WHERE org_id = %s",
                tuple(params),
            )
        return get_org(org_id)

    conn = _sqlite_connect()
    try:
        ensure_org_tables_sqlite(conn)
        assignments = []
        params: list[Any] = []
        for key, value in values.items():
            if value is None or value == "":
                continue
            assignments.append(f"{key} = ?")
            params.append(value)
        if not assignments:
            if onboarding_completed is not True:
                return get_org(org_id)
        now = utcnow_iso()
        if onboarding_completed is True:
            assignments.append("onboarding_completed_at = ?")
            params.append(now)
        assignments.append("updated_at = ?")
        params.extend([now, org_id])
        conn.execute(
            f"UPDATE orgs SET {', '.join(assignments)} WHERE org_id = ?",
            tuple(params),
        )
        conn.commit()
    finally:
        conn.close()
    return get_org(org_id)


def get_org_setup_state(org_id: str) -> dict[str, Any]:
    org = get_org(org_id) or {"org_id": org_id}
    return {
        "org_id": org_id,
        "setup_step": str(org.get("setup_step") or "").strip() or "template",
        "setup_template": str(org.get("setup_template") or "").strip() or None,
        "setup_updated_at": org.get("setup_updated_at"),
        "onboarding_completed_at": org.get("onboarding_completed_at"),
    }


def update_org_setup_state(
    *,
    org_id: str,
    setup_step: str | None = None,
    setup_template: str | None = None,
    onboarding_completed: bool | None = None,
) -> dict[str, Any]:
    ensure_org_tables()
    org_cache_invalidate(org_id)
    values = {
        "setup_step": setup_step,
        "setup_template": setup_template,
    }
    if str(settings.DATA_CONNECTOR or "").strip().lower() == "postgres":
        assignments = []
        params: list[Any] = []
        for key, value in values.items():
            if value is None or value == "":
                continue
            assignments.append(f"{key} = %s")
            params.append(value)
        if assignments or onboarding_completed is not None:
            assignments.append("setup_updated_at = now()")
            if onboarding_completed is True:
                assignments.append("onboarding_completed_at = now()")
            params.append(org_id)
            with _postgres_connect() as conn:
                conn.execute(
                    f"UPDATE public.orgs SET {', '.join(assignments)}, updated_at = now() WHERE org_id = %s",
                    tuple(params),
                )
        return get_org_setup_state(org_id)

    conn = _sqlite_connect()
    try:
        ensure_org_tables_sqlite(conn)
        assignments = []
        params: list[Any] = []
        for key, value in values.items():
            if value is None or value == "":
                continue
            assignments.append(f"{key} = ?")
            params.append(value)
        if assignments or onboarding_completed is not None:
            now = utcnow_iso()
            assignments.append("setup_updated_at = ?")
            params.append(now)
            if onboarding_completed is True:
                assignments.append("onboarding_completed_at = ?")
                params.append(now)
            assignments.append("updated_at = ?")
            params.extend([now, org_id])
            conn.execute(
                f"UPDATE orgs SET {', '.join(assignments)} WHERE org_id = ?",
                tuple(params),
            )
            conn.commit()
    finally:
        conn.close()
    return get_org_setup_state(org_id)


def get_trial_query_count(org_id: str) -> int:
    ensure_org_tables()
    if str(settings.DATA_CONNECTOR or "").strip().lower() == "postgres":
        with _postgres_connect() as conn:
            row = conn.execute(
                "SELECT trial_query_count FROM public.org_usage_counters WHERE org_id = %s",
                (org_id,),
            ).fetchone()
            return int((row or {}).get("trial_query_count") or 0)
    conn = _sqlite_connect()
    try:
        row = conn.execute(
            "SELECT trial_query_count FROM org_usage_counters WHERE org_id = ?",
            (org_id,),
        ).fetchone()
        return int((row or [0])[0] or 0)
    finally:
        conn.close()


def increment_trial_query_count(org_id: str) -> int:
    ensure_org_tables()
    timestamp = utcnow_iso()
    if str(settings.DATA_CONNECTOR or "").strip().lower() == "postgres":
        with _postgres_connect() as conn:
            conn.execute(
                """
                INSERT INTO public.org_usage_counters (org_id, trial_query_count, updated_at)
                VALUES (%s, 1, %s)
                ON CONFLICT (org_id)
                DO UPDATE SET trial_query_count = public.org_usage_counters.trial_query_count + 1,
                              updated_at = EXCLUDED.updated_at
                """,
                (org_id, timestamp),
            )
            row = conn.execute(
                "SELECT trial_query_count FROM public.org_usage_counters WHERE org_id = %s",
                (org_id,),
            ).fetchone()
            return int((row or {}).get("trial_query_count") or 0)
    conn = _sqlite_connect()
    try:
        conn.execute(
            """
            INSERT INTO org_usage_counters (org_id, trial_query_count, updated_at)
            VALUES (?, 1, ?)
            ON CONFLICT(org_id)
            DO UPDATE SET trial_query_count = trial_query_count + 1,
                          updated_at = excluded.updated_at
            """,
            (org_id, timestamp),
        )
        row = conn.execute(
            "SELECT trial_query_count FROM org_usage_counters WHERE org_id = ?",
            (org_id,),
        ).fetchone()
        conn.commit()
        return int((row or [0])[0] or 0)
    finally:
        conn.close()


def update_org_billing_state(
    *,
    org_id: str,
    plan: str | None = None,
    billing_status: str | None = None,
    billing_currency: str | None = None,
    stripe_customer_id: str | None = None,
    stripe_subscription_id: str | None = None,
    billing_email: str | None = None,
    discount_code: str | None = None,
    discount_applied_at: str | None = None,
    pilot_expires_at: str | None = None,
    payment_method_added_at: str | None = None,
) -> dict[str, Any] | None:
    ensure_org_tables()
    org_cache_invalidate(org_id)
    values = {
        "plan": plan,
        "billing_status": billing_status,
        "billing_currency": billing_currency,
        "stripe_customer_id": stripe_customer_id,
        "stripe_subscription_id": stripe_subscription_id,
        "billing_email": billing_email,
        "discount_code": discount_code,
        "discount_applied_at": discount_applied_at,
        "pilot_expires_at": pilot_expires_at,
        "payment_method_added_at": payment_method_added_at,
    }
    if str(settings.DATA_CONNECTOR or "").strip().lower() == "postgres":
        assignments = []
        params: list[Any] = []
        for key, value in values.items():
            if value is None or value == "":
                continue
            assignments.append(f"{key} = %s")
            params.append(value)
        if not assignments:
            return get_org(org_id)
        assignments.extend(["plan_updated_at = now()", "updated_at = now()"])
        params.append(org_id)
        with _postgres_connect() as conn:
            conn.execute(
                f"UPDATE public.orgs SET {', '.join(assignments)} WHERE org_id = %s",
                tuple(params),
            )
        return get_org(org_id)

    conn = _sqlite_connect()
    try:
        ensure_org_tables_sqlite(conn)
        assignments = []
        params: list[Any] = []
        for key, value in values.items():
            if value is None or value == "":
                continue
            assignments.append(f"{key} = ?")
            params.append(value)
        if not assignments:
            return get_org(org_id)
        now = utcnow_iso()
        assignments.extend(["plan_updated_at = ?", "updated_at = ?"])
        params.extend([now, now, org_id])
        conn.execute(
            f"UPDATE orgs SET {', '.join(assignments)} WHERE org_id = ?",
            tuple(params),
        )
        conn.commit()
    finally:
        conn.close()
    return get_org(org_id)


def get_org_member(*, org_id: str, user_id: str) -> dict[str, Any] | None:
    ensure_org_tables()
    if str(settings.DATA_CONNECTOR or "").strip().lower() == "postgres":
        with _postgres_connect() as conn:
            row = conn.execute(
                """
                SELECT org_id, user_id, user_email, role, invited_by, invite_token, invited_at, joined_at, welcome_email_sent_at
                FROM public.org_members
                WHERE org_id = %s AND user_id = %s
                """,
                (org_id, user_id),
            ).fetchone()
            return _normalize_record_values(dict(row)) if row else None
    conn = _sqlite_connect()
    try:
        row = conn.execute(
            """
            SELECT org_id, user_id, user_email, role, invited_by, invite_token, invited_at, joined_at, welcome_email_sent_at
            FROM org_members
            WHERE org_id = ? AND user_id = ?
            """,
            (org_id, user_id),
        ).fetchone()
        return _normalize_record_values(dict(row)) if row else None
    finally:
        conn.close()


def mark_welcome_email_sent(*, org_id: str, user_id: str, sent_at: str | None = None) -> dict[str, Any] | None:
    ensure_org_tables()
    timestamp = str(sent_at or utcnow_iso()).strip() or utcnow_iso()
    if str(settings.DATA_CONNECTOR or "").strip().lower() == "postgres":
        with _postgres_connect() as conn:
            conn.execute(
                """
                UPDATE public.org_members
                SET welcome_email_sent_at = %s
                WHERE org_id = %s AND user_id = %s
                """,
                (timestamp, org_id, user_id),
            )
        return get_org_member(org_id=org_id, user_id=user_id)

    conn = _sqlite_connect()
    try:
        conn.execute(
            """
            UPDATE org_members
            SET welcome_email_sent_at = ?
            WHERE org_id = ? AND user_id = ?
            """,
            (timestamp, org_id, user_id),
        )
        conn.commit()
    finally:
        conn.close()
    return get_org_member(org_id=org_id, user_id=user_id)


def update_org_dataset_state(
    *,
    org_id: str,
    active_import_batch_id: str | None = None,
    active_sqlite_db_path: str | None = None,
    active_import_source_path: str | None = None,
    active_imported_at: str | None = None,
) -> dict[str, Any] | None:
    ensure_org_tables()
    org_cache_invalidate(org_id)
    values = {
        "active_import_batch_id": active_import_batch_id,
        "active_sqlite_db_path": active_sqlite_db_path,
        "active_import_source_path": active_import_source_path,
        "active_imported_at": active_imported_at,
    }
    if str(settings.DATA_CONNECTOR or "").strip().lower() == "postgres":
        assignments = []
        params: list[Any] = []
        for key, value in values.items():
            if value is None or value == "":
                continue
            assignments.append(f"{key} = %s")
            params.append(value)
        if not assignments:
            return get_org(org_id)
        assignments.append("updated_at = now()")
        params.append(org_id)
        with _postgres_connect() as conn:
            conn.execute(
                f"UPDATE public.orgs SET {', '.join(assignments)} WHERE org_id = %s",
                tuple(params),
            )
        return get_org(org_id)

    conn = _sqlite_connect()
    try:
        ensure_org_tables_sqlite(conn)
        assignments = []
        params: list[Any] = []
        for key, value in values.items():
            if value is None or value == "":
                continue
            assignments.append(f"{key} = ?")
            params.append(value)
        if not assignments:
            return get_org(org_id)
        now = utcnow_iso()
        assignments.append("updated_at = ?")
        params.extend([now, org_id])
        conn.execute(
            f"UPDATE orgs SET {', '.join(assignments)} WHERE org_id = ?",
            tuple(params),
        )
        conn.commit()
    finally:
        conn.close()
    return get_org(org_id)


def reset_org_dataset_state(*, org_id: str) -> dict[str, Any] | None:
    """Clear the active imported mart pointers for a fresh template switch."""
    ensure_org_tables()
    org_cache_invalidate(org_id)
    if str(settings.DATA_CONNECTOR or "").strip().lower() == "postgres":
        with _postgres_connect() as conn:
            conn.execute(
                """
                UPDATE public.orgs
                SET active_import_batch_id = NULL,
                    active_sqlite_db_path = NULL,
                    active_import_source_path = NULL,
                    active_imported_at = NULL,
                    updated_at = now()
                WHERE org_id = %s
                """,
                (org_id,),
            )
        return get_org(org_id)

    conn = _sqlite_connect()
    try:
        ensure_org_tables_sqlite(conn)
        conn.execute(
            """
            UPDATE orgs
            SET active_import_batch_id = NULL,
                active_sqlite_db_path = NULL,
                active_import_source_path = NULL,
                active_imported_at = NULL,
                updated_at = ?
            WHERE org_id = ?
            """,
            (utcnow_iso(), org_id),
        )
        conn.commit()
    finally:
        conn.close()
    return get_org(org_id)


def find_org_by_billing_refs(*, stripe_customer_id: str = "", stripe_subscription_id: str = "") -> dict[str, Any] | None:
    ensure_org_tables()
    customer = str(stripe_customer_id or "").strip()
    subscription = str(stripe_subscription_id or "").strip()
    if not customer and not subscription:
        return None
    if str(settings.DATA_CONNECTOR or "").strip().lower() == "postgres":
        with _postgres_connect() as conn:
            row = conn.execute(
                f"""
                SELECT {_ORG_SELECT_COLUMNS}
                FROM public.orgs
                WHERE (%s <> '' AND stripe_customer_id = %s)
                   OR (%s <> '' AND stripe_subscription_id = %s)
                ORDER BY updated_at DESC
                LIMIT 1
                """,
                (customer, customer, subscription, subscription),
            ).fetchone()
            return dict(row) if row else None
    conn = _sqlite_connect()
    try:
        row = conn.execute(
            f"""
            SELECT {_ORG_SELECT_COLUMNS}
            FROM orgs
            WHERE (? <> '' AND stripe_customer_id = ?)
               OR (? <> '' AND stripe_subscription_id = ?)
            ORDER BY updated_at DESC
            LIMIT 1
            """,
            (customer, customer, subscription, subscription),
        ).fetchone()
        return dict(row) if row else None
    finally:
        conn.close()


def update_org_vn_tax(
    *,
    org_id: str,
    vn_company_legal_name: str | None = None,
    vn_tax_code: str | None = None,
    # vn_vat_rate: float now (was int). Old call sites passing int 10 will see
    # the value treated as 10.0 (1000%); update call sites to pass 0.10 instead.
    vn_tax_address: str | None = None,
    vn_vat_rate: float | None = None,
    vn_invoice_email: str | None = None,
) -> dict[str, Any] | None:
    ensure_org_tables()
    org_cache_invalidate(org_id)
    values: dict[str, Any] = {
        "vn_company_legal_name": vn_company_legal_name,
        "vn_tax_code": vn_tax_code,
        "vn_tax_address": vn_tax_address,
        "vn_vat_rate": vn_vat_rate,
        "vn_invoice_email": vn_invoice_email,
    }
    if str(settings.DATA_CONNECTOR or "").strip().lower() == "postgres":
        assignments = []
        params: list[Any] = []
        for key, value in values.items():
            if value is None:
                continue
            assignments.append(f"{key} = %s")
            params.append(value)
        if not assignments:
            return get_org(org_id)
        assignments.append("updated_at = now()")
        params.append(org_id)
        with _postgres_connect() as conn:
            conn.execute(
                f"UPDATE public.orgs SET {', '.join(assignments)} WHERE org_id = %s",
                tuple(params),
            )
        return get_org(org_id)

    conn = _sqlite_connect()
    try:
        ensure_org_tables_sqlite(conn)
        assignments = []
        params_list: list[Any] = []
        for key, value in values.items():
            if value is None:
                continue
            assignments.append(f"{key} = ?")
            params_list.append(value)
        if not assignments:
            return get_org(org_id)
        now = utcnow_iso()
        assignments.append("updated_at = ?")
        params_list.extend([now, org_id])
        conn.execute(
            f"UPDATE orgs SET {', '.join(assignments)} WHERE org_id = ?",
            tuple(params_list),
        )
        conn.commit()
    finally:
        conn.close()
    return get_org(org_id)


# ─── Superadmin cohort ops ────────────────────────────────────────────────────

_COHORT_COLS = (
    "o.org_id, o.org_name, o.industry, o.plan, o.tier, o.seat_limit, "
    "o.created_at, o.activated_at, o.activation_key, "
    "o.active_imported_at, o.pilot_expires_at"
)

_COHORT_SQL_SQLITE = f"""
    SELECT {_COHORT_COLS},
           COALESCE(u.trial_query_count, 0) AS query_count,
           (SELECT user_email FROM org_members
            WHERE org_id = o.org_id AND role = 'admin'
            ORDER BY joined_at LIMIT 1) AS admin_email
    FROM   orgs o
    LEFT JOIN org_usage_counters u ON u.org_id = o.org_id
    ORDER  BY o.created_at DESC
"""

_COHORT_SQL_PG = f"""
    SELECT {_COHORT_COLS},
           COALESCE(u.trial_query_count, 0) AS query_count,
           (SELECT user_email FROM public.org_members
            WHERE org_id = o.org_id AND role = 'admin'
            ORDER BY joined_at LIMIT 1) AS admin_email
    FROM   public.orgs o
    LEFT JOIN public.org_usage_counters u ON u.org_id = o.org_id
    ORDER  BY o.created_at DESC
"""


def list_all_orgs_summary() -> list[dict[str, Any]]:
    """Return lightweight per-org stats for the pilot cohort monitor (superadmin only)."""
    ensure_org_tables()

    def _row_to_dict(row: Any) -> dict[str, Any]:
        keys = ["org_id", "org_name", "industry", "plan", "tier", "seat_limit",
                "created_at", "activated_at", "activation_key", "active_imported_at",
                "pilot_expires_at", "query_count", "admin_email"]
        d = {k: v for k, v in zip(keys, row)} if not hasattr(row, "keys") else dict(row)
        d["is_activated"] = bool(d.get("activation_key") or d.get("activated_at"))
        d["has_data"] = bool(d.get("active_imported_at"))
        d.pop("activation_key", None)  # don't leak the raw key
        return d

    if str(settings.DATA_CONNECTOR or "").strip().lower() == "postgres":
        with _postgres_connect() as conn:
            rows = conn.execute(_COHORT_SQL_PG).fetchall()
        return [_row_to_dict(r) for r in rows]

    conn = _sqlite_connect()
    try:
        rows = conn.execute(_COHORT_SQL_SQLITE).fetchall()
        return [_row_to_dict(r) for r in rows]
    finally:
        conn.close()
