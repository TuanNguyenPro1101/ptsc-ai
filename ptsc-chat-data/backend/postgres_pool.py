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

        pool = ConnectionPool(
            conninfo=database_url,
            min_size=min_size,
            max_size=max_size,
            timeout=timeout,
            kwargs={"row_factory": dict_row},
            open=True,
        )
        _pools[database_url] = pool
        return pool


@contextmanager
def acquire(database_url: str):
    """Acquire a pooled connection. Yields a `psycopg.Connection` with `dict_row`."""
    pool = get_pool(database_url)
    with pool.connection() as conn:
        yield conn


def close_all_pools() -> None:
    with _lock:
        for url, pool in list(_pools.items()):
            try:
                pool.close()
            except Exception:
                pass
            _pools.pop(url, None)
