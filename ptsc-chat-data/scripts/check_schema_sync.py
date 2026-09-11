"""Verify each template's schema.sql is in sync with the hardcoded SCHEMA_DDL in
backend/semantic.py AND verify that ALLOWED_TABLES covers all template tables.

Per the v7 production locked decision (2026-05-16), templates/<slug>/schema.sql is
the authoritative source of truth. backend/semantic.py.SCHEMA_DDL exists only as
a safety fallback when a template file is missing — it must therefore mirror
templates/heavy_industry/schema.sql.

This script:
  1. Parses tables/columns from each templates/<slug>/schema.sql.
  2. Parses tables/columns from backend/semantic.py.SCHEMA_DDL.
  3. Reports any differences for heavy_industry (source-of-truth mirror check).
  4. Verifies ALLOWED_TABLES in semantic.py covers every table across all templates.

Usage:
    python scripts/check_schema_sync.py            # exit 0 if in sync
    python scripts/check_schema_sync.py --strict   # exit 1 on any drift
    python scripts/check_schema_sync.py --all      # check all 4 templates

Wire into CI as a pre-merge check.
"""

from __future__ import annotations

import argparse
import re
import sys
from pathlib import Path

PROJECT_ROOT = Path(__file__).resolve().parent.parent
TEMPLATES_DIR = PROJECT_ROOT / "templates"
SEMANTIC_PY = PROJECT_ROOT / "backend" / "semantic.py"

_TABLE_RE = re.compile(
    r"CREATE\s+TABLE\s+IF\s+NOT\s+EXISTS\s+([a-zA-Z_][a-zA-Z0-9_]*)\s*\((.*?)\);",
    flags=re.IGNORECASE | re.DOTALL,
)

ALL_TEMPLATES = [
    "heavy_industry",
    "commerce_logistics",
    "real_estate_services",
    "mechanical_manufacturing",
    "pmo_task_tracking",
]


def parse_schema(ddl: str) -> dict[str, set[str]]:
    """Return {table_name: {column_names}} from CREATE TABLE statements."""
    out: dict[str, set[str]] = {}
    for table_name, body in _TABLE_RE.findall(ddl):
        cols: set[str] = set()
        for raw_line in body.splitlines():
            line = raw_line.strip().rstrip(",")
            if not line:
                continue
            lowered = line.lower()
            if lowered.startswith(("primary key", "foreign key", "constraint", "unique", "check", "--")):
                continue
            m = re.match(r"([a-zA-Z_][a-zA-Z0-9_]*)\s+", line)
            if m:
                cols.add(m.group(1).lower())
        out[table_name.lower()] = cols
    return out


def extract_semantic_schema_ddl() -> str:
    """Pull the SCHEMA_DDL = \"\"\"...\"\"\" block out of semantic.py."""
    text = SEMANTIC_PY.read_text(encoding="utf-8")
    m = re.search(r'SCHEMA_DDL\s*=\s*"""(.*?)"""', text, flags=re.DOTALL)
    if not m:
        sys.exit("ERROR: SCHEMA_DDL block not found in backend/semantic.py")
    return m.group(1)


def extract_allowed_tables() -> set[str]:
    """Pull the ALLOWED_TABLES list from semantic.py."""
    text = SEMANTIC_PY.read_text(encoding="utf-8")
    m = re.search(r"ALLOWED_TABLES\s*=\s*\[(.*?)\]", text, flags=re.DOTALL)
    if not m:
        sys.exit("ERROR: ALLOWED_TABLES block not found in backend/semantic.py")
    return {
        item.strip().strip('"').strip("'").lower()
        for item in re.findall(r'"([^"]+)"|\'([^\']+)\'', m.group(1))
        for item in [item[0] or item[1]]
        if item.strip()
    }


def diff_schemas(name_a: str, a: dict[str, set[str]],
                 name_b: str, b: dict[str, set[str]]) -> list[str]:
    """Return list of human-readable diff strings."""
    diffs: list[str] = []
    only_a = set(a) - set(b)
    only_b = set(b) - set(a)
    for t in sorted(only_a):
        diffs.append(f"  TABLE in {name_a} only: {t}")
    for t in sorted(only_b):
        diffs.append(f"  TABLE in {name_b} only: {t}")
    for table in sorted(set(a) & set(b)):
        cols_a = a[table]
        cols_b = b[table]
        only_in_a = cols_a - cols_b
        only_in_b = cols_b - cols_a
        if only_in_a:
            diffs.append(f"  {table}: columns in {name_a} only: {sorted(only_in_a)}")
        if only_in_b:
            diffs.append(f"  {table}: columns in {name_b} only: {sorted(only_in_b)}")
    return diffs


def check_allowed_tables_coverage(allowed: set[str], all_template_tables: dict[str, set[str]]) -> list[str]:
    """Check that ALLOWED_TABLES covers all tables from all templates."""
    diffs: list[str] = []
    for template, tables in sorted(all_template_tables.items()):
        missing = tables - allowed
        if missing:
            diffs.append(f"  {template}: tables NOT in ALLOWED_TABLES: {sorted(missing)}")
    return diffs


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--strict", action="store_true",
                        help="Exit non-zero on any drift (for CI)")
    parser.add_argument("--template", default="heavy_industry",
                        help="Template to compare against semantic.py (default: heavy_industry)")
    parser.add_argument("--all", action="store_true",
                        help="Check all 4 templates for ALLOWED_TABLES coverage")
    args = parser.parse_args()

    has_issues = False

    # Part 1: heavy_industry schema DDL mirror check
    template_file = TEMPLATES_DIR / args.template / "schema.sql"
    if not template_file.exists():
        sys.exit(f"ERROR: template schema not found: {template_file}")

    semantic_ddl = extract_semantic_schema_ddl()
    template_ddl = template_file.read_text(encoding="utf-8")

    semantic_schema = parse_schema(semantic_ddl)
    template_schema = parse_schema(template_ddl)

    diffs = diff_schemas("semantic.py SCHEMA_DDL", semantic_schema,
                         f"templates/{args.template}/schema.sql", template_schema)

    if not diffs:
        print(f"OK — semantic.py SCHEMA_DDL is in sync with templates/{args.template}/schema.sql")
        print(f"     ({len(semantic_schema)} tables compared)")
    else:
        print(f"DRIFT detected between semantic.py SCHEMA_DDL and templates/{args.template}/schema.sql:")
        for d in diffs:
            print(d)
        print()
        print("Decision (2026-05-16): templates/<slug>/schema.sql is the source of truth.")
        print("Update backend/semantic.py SCHEMA_DDL to match, or update the template.")
        has_issues = True

    # Part 2: Cross-template ALLOWED_TABLES coverage
    if args.all or args.strict:
        print()
        print("--- Cross-template ALLOWED_TABLES coverage check ---")
        allowed = extract_allowed_tables()
        all_template_tables: dict[str, set[str]] = {}

        for template_name in ALL_TEMPLATES:
            schema_path = TEMPLATES_DIR / template_name / "schema.sql"
            if not schema_path.exists():
                print(f"  WARNING: {template_name}/schema.sql not found — skipping")
                continue
            ddl = schema_path.read_text(encoding="utf-8")
            tables = set(parse_schema(ddl).keys())
            all_template_tables[template_name] = tables
            print(f"  {template_name}: {len(tables)} tables")

        coverage_issues = check_allowed_tables_coverage(allowed, all_template_tables)
        if coverage_issues:
            print("\nALLOWED_TABLES coverage gaps:")
            for issue in coverage_issues:
                print(issue)
            has_issues = True
        else:
            all_table_count = len({t for tables in all_template_tables.values() for t in tables})
            print(f"\n  OK — ALLOWED_TABLES covers all {all_table_count} tables across {len(all_template_tables)} templates")

        # Part 3: Check each template's internal consistency
        for template_name in ALL_TEMPLATES:
            if template_name == args.template:
                continue  # already checked above
            schema_path = TEMPLATES_DIR / template_name / "schema.sql"
            if not schema_path.exists():
                continue
            t_ddl = schema_path.read_text(encoding="utf-8")
            t_schema = parse_schema(t_ddl)
            # Verify every table in this template is in ALLOWED_TABLES
            missing = set(t_schema.keys()) - allowed
            if missing:
                print(f"\n  {template_name}: tables missing from ALLOWED_TABLES: {sorted(missing)}")
                has_issues = True

    if has_issues:
        return 1 if args.strict else 0
    return 0


if __name__ == "__main__":
    sys.exit(main())
