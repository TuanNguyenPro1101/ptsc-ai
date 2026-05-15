"""Lightweight SQLite schema migration runner.

Runs a fixed ordered list of migrations against the operational SQLite DB.
Each migration is idempotent — safe to run multiple times.

Called once at application startup (or from scripts) after init_db().
"""
from __future__ import annotations

import sqlite3
from pathlib import Path
from typing import Callable


def _column_exists(conn: sqlite3.Connection, table: str, column: str) -> bool:
    rows = conn.execute(f"PRAGMA table_info({table})").fetchall()
    return any(row[1] == column for row in rows)


def _table_exists(conn: sqlite3.Connection, table: str) -> bool:
    row = conn.execute(
        "SELECT 1 FROM sqlite_master WHERE type='table' AND name=?", (table,)
    ).fetchone()
    return row is not None


def _add_column_if_missing(
    conn: sqlite3.Connection, table: str, column: str, definition: str
) -> None:
    if _table_exists(conn, table) and not _column_exists(conn, table, column):
        conn.execute(f"ALTER TABLE {table} ADD COLUMN {column} {definition}")


# ─── Migration list ───────────────────────────────────────────────────────────

def _m001_tenant_id(conn: sqlite3.Connection) -> None:
    """Add tenant_id column to multi-tenant-aware tables."""
    tables = [
        "audit_log",
        "feedback",
        "document_chunks",
        "documents",
        "few_shot_examples",
        "semantic_sql_cache",
    ]
    for table in tables:
        _add_column_if_missing(conn, table, "tenant_id", "TEXT NOT NULL DEFAULT 'default'")

    # Indexes (CREATE INDEX IF NOT EXISTS is safe to rerun)
    for table in ("audit_log", "feedback"):
        if _table_exists(conn, table) and _column_exists(conn, table, "created_at"):
            conn.execute(
                f"CREATE INDEX IF NOT EXISTS idx_{table}_tenant_created "
                f"ON {table} (tenant_id, created_at)"
            )
    for table in ("document_chunks", "documents", "few_shot_examples", "semantic_sql_cache"):
        if _table_exists(conn, table):
            conn.execute(
                f"CREATE INDEX IF NOT EXISTS idx_{table}_tenant "
                f"ON {table} (tenant_id)"
            )


def _m002_org_identity(conn: sqlite3.Connection) -> None:
    conn.execute(
        """
        CREATE TABLE IF NOT EXISTS orgs (
            org_id TEXT PRIMARY KEY,
            org_name TEXT NOT NULL,
            industry TEXT NOT NULL DEFAULT 'heavy_industry',
            plan TEXT NOT NULL DEFAULT 'trial',
            trial_ends_at TEXT,
            created_at TEXT NOT NULL DEFAULT (datetime('now')),
            updated_at TEXT NOT NULL DEFAULT (datetime('now'))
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
            joined_at TEXT NOT NULL DEFAULT (datetime('now')),
            PRIMARY KEY (org_id, user_id)
        )
        """
    )
    conn.execute("CREATE INDEX IF NOT EXISTS idx_org_members_org_role ON org_members (org_id, role)")


def _m003_org_billing(conn: sqlite3.Connection) -> None:
    if not _table_exists(conn, "orgs"):
        return
    for column_name, definition in {
        "billing_status": "TEXT NOT NULL DEFAULT 'trialing'",
        "billing_currency": "TEXT",
        "stripe_customer_id": "TEXT",
        "stripe_subscription_id": "TEXT",
        "billing_email": "TEXT",
        "plan_updated_at": "TEXT",
    }.items():
        _add_column_if_missing(conn, "orgs", column_name, definition)


def _m004_org_profile(conn: sqlite3.Connection) -> None:
    if not _table_exists(conn, "orgs"):
        return
    for column_name, definition in {
        "company_size": "TEXT",
        "country": "TEXT",
        "phone": "TEXT",
        "onboarding_completed_at": "TEXT",
    }.items():
        _add_column_if_missing(conn, "orgs", column_name, definition)


def _m005_org_dataset(conn: sqlite3.Connection) -> None:
    if not _table_exists(conn, "orgs"):
        return
    for column_name, definition in {
        "active_import_batch_id": "TEXT",
        "active_sqlite_db_path": "TEXT",
        "active_import_source_path": "TEXT",
        "active_imported_at": "TEXT",
    }.items():
        _add_column_if_missing(conn, "orgs", column_name, definition)


def _m007_tenant_semantic_overrides(conn: sqlite3.Connection) -> None:
    """C4.1 — versioned tenant semantic overrides table."""
    conn.execute(
        """
        CREATE TABLE IF NOT EXISTS tenant_semantic_overrides (
            org_id      TEXT NOT NULL,
            template    TEXT NOT NULL,
            version     INTEGER NOT NULL DEFAULT 1,
            override_yaml TEXT NOT NULL,
            updated_at  TEXT NOT NULL DEFAULT (datetime('now')),
            updated_by  TEXT NOT NULL DEFAULT '',
            PRIMARY KEY (org_id, version)
        )
        """
    )
    conn.execute(
        "CREATE INDEX IF NOT EXISTS idx_tso_org_version "
        "ON tenant_semantic_overrides (org_id, version DESC)"
    )


def _m006_org_semantic_and_retention(conn: sqlite3.Connection) -> None:
    """C4.3: semantic_version for cache-key invalidation on override change.
    C7.6: audit_retention_days for per-org audit log retention policy.
    """
    if not _table_exists(conn, "orgs"):
        return
    for column_name, definition in {
        "semantic_version": "INTEGER NOT NULL DEFAULT 0",
        "audit_retention_days": "INTEGER NOT NULL DEFAULT 90",
    }.items():
        _add_column_if_missing(conn, "orgs", column_name, definition)


_MIGRATIONS: list[tuple[str, Callable[[sqlite3.Connection], None]]] = [
    ("001_tenant_id", _m001_tenant_id),
    ("002_org_identity", _m002_org_identity),
    ("003_org_billing", _m003_org_billing),
    ("004_org_profile", _m004_org_profile),
    ("005_org_dataset", _m005_org_dataset),
    ("006_semantic_and_retention", _m006_org_semantic_and_retention),
    ("007_tenant_semantic_overrides", _m007_tenant_semantic_overrides),
]


# ─── Runner ──────────────────────────────────────────────────────────────────

def run_migrations(db_path: str | Path) -> list[str]:
    """Run all pending migrations against the SQLite database at db_path.

    Returns a list of migration names that were applied.
    """
    conn = sqlite3.connect(str(db_path))
    applied: list[str] = []
    try:
        conn.execute(
            """
            CREATE TABLE IF NOT EXISTS _schema_migrations (
                name TEXT PRIMARY KEY,
                applied_at TEXT NOT NULL DEFAULT (datetime('now'))
            )
            """
        )
        conn.commit()

        done = {
            row[0]
            for row in conn.execute("SELECT name FROM _schema_migrations").fetchall()
        }

        for name, fn in _MIGRATIONS:
            if name in done:
                continue
            fn(conn)
            conn.execute(
                "INSERT OR IGNORE INTO _schema_migrations (name) VALUES (?)", (name,)
            )
            conn.commit()
            applied.append(name)

    finally:
        conn.close()

    return applied
