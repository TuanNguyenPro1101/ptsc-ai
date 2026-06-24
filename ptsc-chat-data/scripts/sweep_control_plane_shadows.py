#!/usr/bin/env python3
"""Sweep (and optionally drop) control-plane shadow tables from tenant schemas.

Control-plane tables must live ONLY in ``public`` (ADR-019). Before the
store-level fix, an unqualified ``CREATE TABLE`` under a tenant ``search_path``
created same-named shadows inside ``org_<tenant>`` schemas, splitting data.

This is the ops cleanup. Pilot/QA tenant data is disposable, so the shadows are
**dropped** (not migrated): ``public`` is the single source of truth and the new
DDL event trigger prevents any new shadow.

Usage:
    python scripts/sweep_control_plane_shadows.py            # report only (default)
    python scripts/sweep_control_plane_shadows.py --drop     # drop the shadows

Set ``DATABASE_URL`` (or run via ``railway run`` with ``.env`` moved aside so the
real prod env is used).
"""

from __future__ import annotations

import argparse
import os
import sys
from pathlib import Path

BACKEND = Path(__file__).resolve().parents[1] / "backend"
if str(BACKEND) not in sys.path:
    sys.path.insert(0, str(BACKEND))

from control_plane_tables import CONTROL_PLANE_TABLES  # noqa: E402


def _database_url() -> str:
    return (
        os.environ.get("DATABASE_URL")
        or os.environ.get("LEARNING_DATABASE_URL")
        or os.environ.get("RAG_DATABASE_URL")
        or ""
    ).strip()


def _find_shadows(conn) -> list[tuple[str, str]]:
    rows = conn.execute(
        r"""
        SELECT table_schema, table_name
        FROM information_schema.tables
        WHERE table_schema LIKE 'org\_%%' ESCAPE '\'
          AND table_name = ANY(%s)
        ORDER BY table_schema, table_name
        """,
        (list(CONTROL_PLANE_TABLES),),
    ).fetchall()
    return [(str(r["table_schema"]), str(r["table_name"])) for r in rows]


def _count(conn, schema: str, table: str) -> int:
    from psycopg import sql

    row = conn.execute(
        sql.SQL("SELECT COUNT(*) AS n FROM {}").format(sql.Identifier(schema, table))
    ).fetchone()
    return int((row or {}).get("n") or 0)


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--drop", action="store_true", help="DROP the shadow tables (default: report only).")
    args = parser.parse_args()

    url = _database_url()
    if not url.startswith("postgres"):
        print("No Postgres DATABASE_URL; nothing to do.")
        return 0

    from psycopg import sql

    from postgres_pool import acquire

    with acquire(url) as conn:
        conn.execute("SET search_path TO public")
        shadows = _find_shadows(conn)
        if not shadows:
            print("No control-plane shadow tables found in any tenant schema. ✅")
            return 0
        print(f"Found {len(shadows)} control-plane shadow table(s):")
        for schema, table in shadows:
            print(f"  {schema}.{table}  rows={_count(conn, schema, table)}")
        if not args.drop:
            print("\n(report only — pass --drop to remove them)")
            return 0
        print("\nDropping shadows...")
        for schema, table in shadows:
            conn.execute(sql.SQL("DROP TABLE IF EXISTS {} CASCADE").format(sql.Identifier(schema, table)))
            print(f"  dropped {schema}.{table}")
        remaining = _find_shadows(conn)
        print(f"\nDone. Remaining shadows: {len(remaining)}")
        return 0 if not remaining else 1


if __name__ == "__main__":
    raise SystemExit(main())
