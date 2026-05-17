"""Seed curated few-shot examples from templates/<slug>/few_shot_examples.jsonl
into the existing `few_shot_examples` table managed by backend/learning_store.py.

The retrieval pipeline at backend/sql_engine.py:1389 will automatically pick up
these rows via the existing retrieve_few_shots() function — no other code changes
needed.

Usage
-----
    # Seed for one tenant (uses tenant's industry from orgs table)
    python scripts/seed_curated_few_shots.py --tenant acme-epc

    # Seed for all active tenants
    python scripts/seed_curated_few_shots.py --all

    # Dry-run (preview without inserting)
    python scripts/seed_curated_few_shots.py --all --dry-run

    # Re-seed (delete existing curated rows for tenant first, then insert)
    python scripts/seed_curated_few_shots.py --tenant acme-epc --replace

    # Custom DB path
    python scripts/seed_curated_few_shots.py --all --db /path/to/tenant.db

Per locked decision (2026-05-16): templates/<slug>/few_shot_examples.jsonl is the
source of truth for curated examples. This script promotes them with
source='curated_template' (distinct from source='feedback' which comes from
positive user ratings via promote_feedback_example()).
"""

from __future__ import annotations

import argparse
import json
import sqlite3
import sys
from pathlib import Path
from typing import Any

PROJECT_ROOT = Path(__file__).resolve().parent.parent
TEMPLATES_DIR = PROJECT_ROOT / "templates"

# Ensure backend modules are importable
sys.path.insert(0, str(PROJECT_ROOT / "backend"))

from learning_store import (  # type: ignore[import-not-found]
    ensure_learning_tables,
    promote_curated_examples,
)


def load_jsonl(path: Path) -> list[dict[str, Any]]:
    examples: list[dict[str, Any]] = []
    if not path.exists():
        return examples
    with path.open("r", encoding="utf-8") as f:
        for line_num, raw_line in enumerate(f, start=1):
            line = raw_line.strip()
            if not line:
                continue
            try:
                examples.append(json.loads(line))
            except json.JSONDecodeError as e:
                print(f"  WARN: skip malformed line {line_num} of {path.name}: {e}",
                      file=sys.stderr)
    return examples


def get_tenant_industry(conn: sqlite3.Connection, tenant_id: str) -> str | None:
    row = conn.execute(
        "SELECT industry FROM orgs WHERE org_id = ?", (tenant_id,)
    ).fetchone()
    return row[0] if row else None


def list_active_tenants(conn: sqlite3.Connection) -> list[tuple[str, str]]:
    rows = conn.execute(
        """
        SELECT org_id, industry FROM orgs
        WHERE COALESCE(billing_status, 'trialing') IN ('trialing', 'active')
        ORDER BY created_at
        """
    ).fetchall()
    return [(str(r[0]), str(r[1])) for r in rows]


def seed_tenant(
    conn: sqlite3.Connection,
    *,
    tenant_id: str,
    industry: str,
    dry_run: bool = False,
    replace: bool = False,
) -> dict[str, Any]:
    jsonl_path = TEMPLATES_DIR / industry / "few_shot_examples.jsonl"
    examples = load_jsonl(jsonl_path)

    if not examples:
        print(f"  [{tenant_id}] no curated examples at {jsonl_path}")
        return {"tenant": tenant_id, "industry": industry, "read": 0,
                "inserted": 0, "skipped_no_sql": 0, "duplicates": 0}

    if dry_run:
        with_sql = sum(1 for ex in examples if str(ex.get("sql") or "").strip())
        without_sql = len(examples) - with_sql
        print(f"  [DRY] {tenant_id} (industry={industry}): would seed {with_sql} "
              f"with-SQL rows, skip {without_sql} no-SQL (document_lookup)")
        return {"tenant": tenant_id, "industry": industry, "read": len(examples),
                "inserted": 0, "skipped_no_sql": without_sql, "duplicates": 0}

    ensure_learning_tables(conn)
    stats = promote_curated_examples(
        conn, examples=examples, tenant_id=tenant_id, replace=replace,
    )
    conn.commit()
    print(f"  [{tenant_id}] industry={industry}: "
          f"read={len(examples)}, inserted={stats['inserted']}, "
          f"skipped_no_sql={stats['skipped_no_sql']}, duplicates={stats['duplicates']}")
    return {"tenant": tenant_id, "industry": industry, "read": len(examples), **stats}


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    g = parser.add_mutually_exclusive_group(required=True)
    g.add_argument("--tenant", help="Tenant org_id to seed")
    g.add_argument("--all", action="store_true", help="Seed all active tenants")
    parser.add_argument("--dry-run", action="store_true", help="Preview without inserting")
    parser.add_argument("--replace", action="store_true",
                        help="Delete existing curated rows for tenant first")
    parser.add_argument("--db", default=str(PROJECT_ROOT / "ptsc_demo.db"),
                        help="SQLite DB path (default: ptsc_demo.db)")
    args = parser.parse_args()

    db_path = Path(args.db)
    if not db_path.exists():
        sys.exit(f"ERROR: DB not found: {db_path}")

    conn = sqlite3.connect(str(db_path))
    conn.row_factory = sqlite3.Row

    try:
        if args.all:
            tenants = list_active_tenants(conn)
            if not tenants:
                print("No active tenants found.")
                return 0
            print(f"Seeding {len(tenants)} active tenant(s)...")
            totals = {"read": 0, "inserted": 0, "skipped_no_sql": 0, "duplicates": 0}
            for org_id, industry in tenants:
                result = seed_tenant(
                    conn, tenant_id=org_id, industry=industry,
                    dry_run=args.dry_run, replace=args.replace,
                )
                for k in totals:
                    totals[k] += result.get(k, 0)
            print()
            print(f"TOTAL: read={totals['read']}, inserted={totals['inserted']}, "
                  f"skipped_no_sql={totals['skipped_no_sql']}, duplicates={totals['duplicates']}")
        else:
            industry = get_tenant_industry(conn, args.tenant)
            if not industry:
                sys.exit(f"ERROR: tenant {args.tenant} not found in orgs table")
            seed_tenant(
                conn, tenant_id=args.tenant, industry=industry,
                dry_run=args.dry_run, replace=args.replace,
            )
    finally:
        conn.close()

    return 0


if __name__ == "__main__":
    sys.exit(main())
