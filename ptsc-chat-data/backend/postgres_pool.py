"""Central Postgres connection-pool registry.

One `psycopg_pool.ConnectionPool` per unique database URL. Lazily initialized
on first request and reused across `data_connector`, `learning_store`, and
`document_store`. Pool lifecycle is closed via `close_all_pools()` from the
FastAPI shutdown hook.

Tests that don't touch Postgres never trigger pool creation.
"""

from __future__ import annotations

import threading
from contextlib import contextmanager
from typing import Any

from config import settings

_lock = threading.Lock()
_pools: dict[str, Any] = {}


def _resolve_org_id(org_id: str | None) -> str:
    if org_id is not None:
        return str(org_id or "").strip()
    try:
        from request_context import get_current_org_id

        return get_current_org_id()
    except Exception:
        return "default"


def _safe_schema_suffix(org_id: str) -> str:
    cleaned = str(org_id or "").strip()
    if not cleaned:
        return ""
    allowed = set("abcdefghijklmnopqrstuvwxyzABCDEFGHIJKLMNOPQRSTUVWXYZ0123456789_-")
    if any(ch not in allowed for ch in cleaned) or len(cleaned) > 63:
        raise ValueError(f"Unsafe org_id for schema search_path: {org_id!r}")
    return cleaned


def _import_pool_cls():
    try:
        from psycopg_pool import ConnectionPool
    except ImportError as exc:
        raise RuntimeError(
            "psycopg_pool is required for Postgres pooling. "
            "Install backend requirements (`pip install -r requirements.txt`)."
        ) from exc
    return ConnectionPool


def _import_dict_row():
    try:
        from psycopg.rows import dict_row
    except ImportError as exc:
        raise RuntimeError(
            "psycopg is required for Postgres connectivity. "
            "Install backend requirements (`pip install -r requirements.txt`)."
        ) from exc
    return dict_row


def _configure_conn(conn) -> None:
    """Disable psycopg3 auto-prepare on every pooled connection.

    Supabase's connection pooler (pgBouncer, port 6543) runs in transaction
    mode and does NOT support prepared statements — server connections are
    recycled between clients, so a statement prepared on connection A may
    collide with a later prepare attempt on the same recycled connection.
    Setting prepare_threshold=None tells psycopg3 to always send queries as
    simple protocol messages instead of preparing them.
    """
    conn.prepare_threshold = None


def get_pool(database_url: str):
    if not database_url:
        raise RuntimeError("Postgres pool requested without DATABASE_URL")

    with _lock:
        pool = _pools.get(database_url)
        if pool is not None:
            return pool

        ConnectionPool = _import_pool_cls()
        dict_row = _import_dict_row()

        min_size = max(int(settings.POSTGRES_POOL_MIN or 1), 1)
        max_size = max(int(settings.POSTGRES_POOL_MAX or min_size), min_size)
        timeout = float(settings.POSTGRES_POOL_TIMEOUT_SECONDS or 30.0)

        # Resilience against Supabase closing idle server-side connections: validate
        # liveness on acquire (discard + replace a dead conn instead of handing it
        # out → no "SSL error: unexpected eof while reading" on the first query) and
        # recycle connections proactively before the server times them out.
        pool_kwargs: dict[str, Any] = {
            "conninfo": database_url,
            "min_size": min_size,
            "max_size": max_size,
            "timeout": timeout,
            "kwargs": {"row_factory": dict_row},
            "configure": _configure_conn,
            "open": True,
        }
        if getattr(settings, "POSTGRES_POOL_CHECK_CONNECTION", True):
            pool_kwargs["check"] = ConnectionPool.check_connection
        max_lifetime = float(getattr(settings, "POSTGRES_POOL_MAX_LIFETIME_SECONDS", 0) or 0)
        if max_lifetime > 0:
            pool_kwargs["max_lifetime"] = max_lifetime
        max_idle = float(getattr(settings, "POSTGRES_POOL_MAX_IDLE_SECONDS", 0) or 0)
        if max_idle > 0:
            pool_kwargs["max_idle"] = max_idle

        pool = ConnectionPool(**pool_kwargs)
        _pools[database_url] = pool
        return pool


@contextmanager
def acquire(database_url: str, org_id: str | None = None, *, include_public: bool = True):
    """Acquire a pooled connection. Yields a `psycopg.Connection` with `dict_row`.

    If org_id is provided, sets search_path to the tenant schema. Callers can
    opt out of `public` fallback for tenant data-plane reads by passing
    include_public=False. The schema identifier is double-quoted because org_id
    is allowed to contain dashes (per C1.1 regex `[a-zA-Z0-9_-]{1,63}`) which
    are not valid in unquoted Postgres identifiers.
    """
    pool = get_pool(database_url)
    with pool.connection() as conn:
        resolved_org_id = _resolve_org_id(org_id)
        if resolved_org_id and resolved_org_id != "default":
            schema_suffix = _safe_schema_suffix(resolved_org_id)
            # Double-quote to permit dashes (e.g. "org_members-invite-org") —
            # `_safe_schema_suffix` already rejects characters outside [A-Za-z0-9_-].
            if include_public:
                conn.execute(f'SET search_path TO "org_{schema_suffix}", public')
            else:
                conn.execute(f'SET search_path TO "org_{schema_suffix}"')
        else:
            # Pooled connections are reused across tenant data-plane reads and
            # shared public control-plane work (RAG docs, org/policy tables).
            # Resetting search_path here prevents a previous tenant-only
            # `include_public=False` checkout from leaking into the next caller.
            conn.execute("SET search_path TO public")
        conn.execute("SELECT set_config('app.tenant_id', %s, true)", (resolved_org_id or "default",))
        yield conn


@contextmanager
def acquire_public(database_url: str):
    """Acquire a pooled conn pinned to ``public`` for control-plane stores.

    Control-plane tables are tenant-scoped by row filters (``tenant_id`` /
    ``org_id``), not by tenant schema. Forcing ``search_path = public`` keeps
    pooled tenant connections from reading or creating same-named shadow tables
    inside ``org_<tenant>`` schemas.
    """
    with acquire(database_url) as conn:
        conn.execute("SET search_path TO public")
        yield conn


def close_all_pools() -> None:
    with _lock:
        for url, pool in list(_pools.items()):
            try:
                pool.close()
            except Exception:
                pass
            _pools.pop(url, None)
