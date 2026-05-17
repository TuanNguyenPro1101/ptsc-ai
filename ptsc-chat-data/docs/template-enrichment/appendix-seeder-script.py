"""
appendix-seeder-script.py

DESIGN APPENDIX — proposal for `scripts/seed_curated_few_shots.py`.

Status: DRAFT. Not wired into project yet. Copy to scripts/ when Phase 4 begins.

Purpose
-------
Bulk-load curated few-shot examples from `templates/<slug>/few_shot_examples.jsonl`
into the existing `few_shot_examples` table (managed by backend/learning_store.py).

Uses `source='curated_template'` to distinguish from `source='feedback'` examples
that are promoted from user thumbs-up.

The existing `retrieve_few_shots()` function in learning_store.py will automatically
pick up these curated examples — no other code changes needed.

Usage
-----
    # Seed for a specific tenant (uses tenant's industry from orgs table)
    python scripts/seed_curated_few_shots.py --tenant acme-epc

    # Seed for all active tenants
    python scripts/seed_curated_few_shots.py --all

    # Dry-run (preview without inserting)
    python scripts/seed_curated_few_shots.py --tenant acme-epc --dry-run

    # Re-seed (delete existing curated rows first)
    python scripts/seed_curated_few_shots.py --tenant acme-epc --replace

Integration with tenant_provisioner
-----------------------------------
Wire `seed_curated_for_tenant(tenant_id)` into tenant_provisioner.py so that
new organisations are automatically seeded with curated examples for their
industry. Pseudocode:

    # backend/tenant_provisioner.py
    def provision_new_org(org_id, industry, ...):
        ...
        if settings.ENABLE_CURATED_FEWSHOT:
            from scripts.seed_curated_few_shots import seed_curated_for_tenant
            seed_curated_for_tenant(org_id)
"""

from __future__ import annotations

import argparse
import json
import sqlite3
import sys
from pathlib import Path
from typing import Any

# Adjust import paths to project layout
PROJECT_ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(PROJECT_ROOT))

from backend.learning_store import (  # type: ignore[import-not-found]
    _embedding_json,
    LOCAL_EMBEDDING_MODEL,
)


def load_jsonl(path: Path) -> list[dict[str, Any]]:
    """Read a JSONL file and return list of parsed objects."""
    if not path.exists():
        return []
    examples: list[dict[str, Any]] = []
    with path.open("r", encoding="utf-8") as f:
        for line_num, line in enumerate(f, start=1):
            line = line.strip()
            if not line:
                continue
            try:
                examples.append(json.loads(line))
            except json.JSONDecodeError as e:
                print(f"  WARN line {line_num} of {path}: {e}", file=sys.stderr)
    return examples


def example_to_row(example: dict[str, Any], tenant_id: str) -> dict[str, Any] | None:
    """Convert a few-shot example dict into a few_shot_examples table row.

    Skips examples that have no SQL (e.g. document_lookup intent) — those are
    for the document RAG path, not SQL retrieval.
    """
    sql = example.get("sql")
    if not sql:
        return None  # document_lookup or similar — skip for SQL retrieval

    query_id = example["id"]
    question = example["q"]
    tables_used = json.dumps(example.get("tables_used", []))

    return {
        "tenant_id": tenant_id,
        "query_id": f"curated:{query_id}",  # namespace to avoid collisions
        "question": question,
        "sql": sql.strip(),
        "tables_used": tables_used,
        "question_embedding": _embedding_json(question),
        "embedding_model": LOCAL_EMBEDDING_MODEL,
        "user_id": "system:curated",
        "source": "curated_template",
        "created_at": "2026-05-16T00:00:00Z",  # frozen at seed time; updated on replace
    }


def get_tenant_industry(conn: sqlite3.Connection, tenant_id: str) -> str | None:
    row = conn.execute(
        "SELECT industry FROM orgs WHERE org_id = ?", (tenant_id,)
    ).fetchone()
    return row[0] if row else None


def find_template_jsonl(template_slug: str) -> Path:
    """Resolve path to templates/<slug>/few_shot_examples.jsonl."""
    return PROJECT_ROOT / "templates" / template_slug / "few_shot_examples.jsonl"


def seed_curated_for_tenant(
    conn: sqlite3.Connection,
    *,
    tenant_id: str,
    replace: bool = False,
    dry_run: bool = False,
) -> dict[str, int]:
    """Seed curated examples for one tenant.

    Returns dict with counts: {'read': N, 'inserted': M, 'skipped': K}.
    """
    industry = get_tenant_industry(conn, tenant_id)
    if not industry:
        print(f"ERROR: tenant {tenant_id} not found in orgs table", file=sys.stderr)
        return {"read": 0, "inserted": 0, "skipped": 0}

    jsonl_path = find_template_jsonl(industry)
    if not jsonl_path.exists():
        print(f"WARN: no curated examples for industry {industry} at {jsonl_path}")
        return {"read": 0, "inserted": 0, "skipped": 0}

    examples = load_jsonl(jsonl_path)
    rows = [r for r in (example_to_row(e, tenant_id) for e in examples) if r]

    if dry_run:
        print(f"[DRY] Would seed {len(rows)} rows for tenant {tenant_id} (industry={industry})")
        for r in rows[:3]:
            print(f"  - {r['query_id']}: {r['question'][:80]}")
        if len(rows) > 3:
            print(f"  ... + {len(rows) - 3} more")
        return {"read": len(examples), "inserted": 0, "skipped": len(examples) - len(rows)}

    if replace:
        deleted = conn.execute(
            "DELETE FROM few_shot_examples WHERE tenant_id = ? AND source = 'curated_template'",
            (tenant_id,),
        ).rowcount
        print(f"  Deleted {deleted} existing curated rows for tenant {tenant_id}")

    inserted = 0
    for r in rows:
        try:
            conn.execute(
                """
                INSERT OR IGNORE INTO few_shot_examples (
                    tenant_id, query_id, question, sql, tables_used,
                    question_embedding, embedding_model, user_id, source, created_at
                )
                VALUES (
                    :tenant_id, :query_id, :question, :sql, :tables_used,
                    :question_embedding, :embedding_model, :user_id, :source, :created_at
                )
                """,
                r,
            )
            inserted += conn.total_changes - inserted  # rough
        except sqlite3.IntegrityError as e:
            print(f"  WARN insert {r['query_id']}: {e}", file=sys.stderr)

    conn.commit()
    skipped = len(examples) - len(rows)
    print(f"  Tenant {tenant_id} (industry={industry}): inserted {inserted}, skipped {skipped} (no-SQL)")
    return {"read": len(examples), "inserted": inserted, "skipped": skipped}


def main():
    parser = argparse.ArgumentParser(description="Seed curated few-shot examples.")
    parser.add_argument("--tenant", help="Tenant org_id to seed (mutually exclusive with --all)")
    parser.add_argument("--all", action="store_true", help="Seed all active tenants")
    parser.add_argument("--dry-run", action="store_true", help="Preview without inserting")
    parser.add_argument("--replace", action="store_true",
                        help="Delete existing curated_template rows first")
    parser.add_argument("--db", default=str(PROJECT_ROOT / "ptsc_demo.db"),
                        help="Path to SQLite DB (default: ptsc_demo.db)")
    args = parser.parse_args()

    if not args.tenant and not args.all:
        parser.error("Must specify --tenant TENANT_ID or --all")

    conn = sqlite3.connect(args.db)
    conn.row_factory = sqlite3.Row

    try:
        if args.all:
            rows = conn.execute(
                "SELECT org_id FROM orgs WHERE billing_status IN ('trialing', 'active')"
            ).fetchall()
            total = {"read": 0, "inserted": 0, "skipped": 0}
            for r in rows:
                result = seed_curated_for_tenant(
                    conn, tenant_id=r[0], replace=args.replace, dry_run=args.dry_run
                )
                for k, v in result.items():
                    total[k] += v
            print(f"\nTotal across {len(rows)} tenants: {total}")
        else:
            seed_curated_for_tenant(
                conn, tenant_id=args.tenant, replace=args.replace, dry_run=args.dry_run
            )
    finally:
        conn.close()


if __name__ == "__main__":
    main()
