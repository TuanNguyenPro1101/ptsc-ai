"""Verify each template's schema.sql is in sync with the hardcoded SCHEMA_DDL in
backend/semantic.py.

Per the v7 production locked decision (2026-05-16), templates/<slug>/schema.sql is
the authoritative source of truth. backend/semantic.py.SCHEMA_DDL exists only as
a safety fallback when a template file is missing — it must therefore mirror
templates/heavy_industry/schema.sql.

This script:
  1. Parses tables/columns from each templates/<slug>/schema.sql.
  2. Parses tables/columns from backend/semantic.py.SCHEMA_DDL.
  3. Reports any differences.

Usage:
    python scripts/check_schema_sync.py            # exit 0 if in sync
    python scripts/check_schema_sync.py --strict   # exit 1 on any drift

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


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--strict", action="store_true",
                        help="Exit non-zero on any drift (for CI)")
    parser.add_argument("--template", default="heavy_industry",
                        help="Template to compare against semantic.py (default: heavy_industry)")
    args = parser.parse_args()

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
        return 0

    print(f"DRIFT detected between semantic.py SCHEMA_DDL and templates/{args.template}/schema.sql:")
    for d in diffs:
        print(d)
    print()
    print("Decision (2026-05-16): templates/<slug>/schema.sql is the source of truth.")
    print("Update backend/semantic.py SCHEMA_DDL to match, or update the template.")

    return 1 if args.strict else 0


if __name__ == "__main__":
    sys.exit(main())
