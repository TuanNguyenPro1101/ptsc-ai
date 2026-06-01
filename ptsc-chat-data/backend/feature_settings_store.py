"""Tenant-scoped control-plane storage for workspace feature toggles."""

from __future__ import annotations

import datetime as dt
import sqlite3
import threading
from typing import Any

from config import settings
from org_store import get_org
from request_context import get_current_org_id, get_current_user_id

FEATURE_KEY_WEB_SEARCH = "web_search"

_pg_tables_ensured = False
_pg_tables_lock = threading.Lock()


def _resolved_org_id(org_id: str | None = None) -> str:
    resolved = str(org_id or "").strip()
    if resolved:
        return resolved
    return str(get_current_org_id() or "default").strip() or "default"


def _resolved_user_id(user_id: str | None = None) -> str:
    resolved = str(user_id or "").strip()
    if resolved:
        return resolved
    return str(get_current_user_id("system") or "system")


def _effective_org_tier(org: dict[str, Any] | None) -> str:
    payload = dict(org or {})
    tier = str(payload.get("tier") or "").strip().lower()
    if tier:
        return tier
    plan = str(payload.get("plan") or "").strip().lower()
    if plan in {"starter", "growth", "business"}:
        return plan
    return plan or "trial"


def _required_tiers() -> list[str]:
    return settings.web_search_agent_tiers_list


def _serialize_timestamp(value: Any) -> str | None:
    if value in (None, ""):
        return None
    if isinstance(value, dt.datetime):
        serialized = value.astimezone(dt.timezone.utc).isoformat()
        return serialized.replace("+00:00", "Z")
    if isinstance(value, dt.date):
        return value.isoformat()
    text = str(value).strip()
    return text or None


def _connect_sqlite() -> sqlite3.Connection:
    conn = sqlite3.connect(settings.DB_PATH)
    conn.row_factory = sqlite3.Row
    return conn


def _is_postgres() -> bool:
    return str(settings.DATA_CONNECTOR or "").strip().lower() == "postgres"


def _pg_tables_sql() -> str:
    return """
CREATE TABLE IF NOT EXISTS public.org_feature_settings (
    org_id TEXT NOT NULL REFERENCES public.orgs(org_id) ON DELETE CASCADE,
    feature_key TEXT NOT NULL,
    enabled BOOLEAN NOT NULL DEFAULT TRUE,
    updated_by TEXT NOT NULL DEFAULT '',
    updated_at TIMESTAMPTZ NOT NULL DEFAULT now(),
    PRIMARY KEY (org_id, feature_key)
);
CREATE INDEX IF NOT EXISTS idx_org_feature_settings_org ON public.org_feature_settings(org_id);
"""


def _ensure_sqlite_tables(conn: sqlite3.Connection) -> None:
    conn.executescript(
        """
        CREATE TABLE IF NOT EXISTS org_feature_settings (
            org_id TEXT NOT NULL,
            feature_key TEXT NOT NULL,
            enabled INTEGER NOT NULL DEFAULT 1,
            updated_by TEXT NOT NULL DEFAULT '',
            updated_at TEXT NOT NULL DEFAULT (datetime('now')),
            PRIMARY KEY (org_id, feature_key)
        );
        CREATE INDEX IF NOT EXISTS idx_org_feature_settings_org ON org_feature_settings(org_id);
        """
    )


def _ensure_postgres_tables(database_url: str) -> None:
    global _pg_tables_ensured
    if _pg_tables_ensured:
        return
    from postgres_pool import acquire

    with _pg_tables_lock:
        if _pg_tables_ensured:
            return
        with acquire(database_url) as conn:
            conn.execute(_pg_tables_sql())
        _pg_tables_ensured = True


def _connect_postgres():
    from postgres_pool import acquire

    database_url = str(settings.DATABASE_URL or "").strip()
    if not database_url:
        raise RuntimeError("Feature settings require DATABASE_URL for Postgres mode")
    _ensure_postgres_tables(database_url)
    return acquire(database_url)


def get_feature_setting(feature_key: str, *, org_id: str | None = None) -> dict[str, Any] | None:
    resolved_org_id = _resolved_org_id(org_id)
    normalized_feature_key = str(feature_key or "").strip().lower()
    if _is_postgres():
        with _connect_postgres() as conn:
            row = conn.execute(
                """
                SELECT org_id, feature_key, enabled, updated_by, updated_at
                FROM public.org_feature_settings
                WHERE org_id = %s AND feature_key = %s
                """,
                (resolved_org_id, normalized_feature_key),
            ).fetchone()
    else:
        conn = _connect_sqlite()
        try:
            _ensure_sqlite_tables(conn)
            row = conn.execute(
                """
                SELECT org_id, feature_key, enabled, updated_by, updated_at
                FROM org_feature_settings
                WHERE org_id = ? AND feature_key = ?
                """,
                (resolved_org_id, normalized_feature_key),
            ).fetchone()
        finally:
            conn.close()
    if not row:
        return None
    payload = dict(row)
    payload["enabled"] = bool(payload.get("enabled"))
    payload["updated_at"] = _serialize_timestamp(payload.get("updated_at"))
    return payload


def upsert_feature_setting(
    feature_key: str,
    *,
    enabled: bool,
    org_id: str | None = None,
    updated_by: str | None = None,
) -> dict[str, Any]:
    resolved_org_id = _resolved_org_id(org_id)
    normalized_feature_key = str(feature_key or "").strip().lower()
    resolved_updated_by = _resolved_user_id(updated_by)

    if _is_postgres():
        with _connect_postgres() as conn:
            row = conn.execute(
                """
                INSERT INTO public.org_feature_settings (org_id, feature_key, enabled, updated_by, updated_at)
                VALUES (%s, %s, %s, %s, now())
                ON CONFLICT (org_id, feature_key)
                DO UPDATE SET
                    enabled = EXCLUDED.enabled,
                    updated_by = EXCLUDED.updated_by,
                    updated_at = now()
                RETURNING org_id, feature_key, enabled, updated_by, updated_at
                """,
                (resolved_org_id, normalized_feature_key, bool(enabled), resolved_updated_by),
            ).fetchone()
    else:
        conn = _connect_sqlite()
        try:
            _ensure_sqlite_tables(conn)
            conn.execute(
                """
                INSERT INTO org_feature_settings (org_id, feature_key, enabled, updated_by, updated_at)
                VALUES (?, ?, ?, ?, datetime('now'))
                ON CONFLICT(org_id, feature_key)
                DO UPDATE SET
                    enabled = excluded.enabled,
                    updated_by = excluded.updated_by,
                    updated_at = datetime('now')
                """,
                (resolved_org_id, normalized_feature_key, int(bool(enabled)), resolved_updated_by),
            )
            conn.commit()
            row = conn.execute(
                """
                SELECT org_id, feature_key, enabled, updated_by, updated_at
                FROM org_feature_settings
                WHERE org_id = ? AND feature_key = ?
                """,
                (resolved_org_id, normalized_feature_key),
            ).fetchone()
        finally:
            conn.close()

    payload = dict(row or {})
    payload["enabled"] = bool(payload.get("enabled"))
    payload["updated_at"] = _serialize_timestamp(payload.get("updated_at"))
    return payload


def resolve_web_search_feature_state(*, org_id: str | None = None, org: dict[str, Any] | None = None) -> dict[str, Any]:
    resolved_org_id = _resolved_org_id(org_id)
    org_payload = dict(org or get_org(resolved_org_id) or {})
    org_tier = _effective_org_tier(org_payload)
    required_tiers = _required_tiers()
    deployment_enabled = bool(settings.WEB_SEARCH_AGENT_ENABLED)
    tier_allowed = org_tier in required_tiers
    allowed = bool(deployment_enabled and tier_allowed)
    stored = get_feature_setting(FEATURE_KEY_WEB_SEARCH, org_id=resolved_org_id)
    configured_enabled = (
        bool(stored.get("enabled"))
        if stored is not None
        else bool(settings.WEB_SEARCH_AGENT_DEFAULT_ON)
    )
    enabled = bool(allowed and configured_enabled)

    locked_reason: str | None = None
    if not deployment_enabled:
        locked_reason = "Web search đang bị tắt ở cấp hệ thống."
    elif not tier_allowed:
        locked_reason = (
            "Workspace hiện tại chưa có quyền dùng Web Search. "
            f"Cần nâng cấp lên {', '.join(t.title() for t in required_tiers)}."
        )

    return {
        "feature_key": FEATURE_KEY_WEB_SEARCH,
        "allowed": allowed,
        "enabled": enabled,
        "locked_reason": locked_reason,
        "required_tiers": required_tiers,
        "org_tier": org_tier,
        "updated_at": _serialize_timestamp(stored.get("updated_at")) if stored else None,
        "updated_by": stored.get("updated_by") if stored else None,
        "configured_enabled": configured_enabled,
    }
