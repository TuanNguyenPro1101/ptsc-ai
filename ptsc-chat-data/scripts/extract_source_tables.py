"""F-SEM.2b — Backfill source_tables for all metric definitions.

Parses formula.expression for each metric in templates/<industry>/metrics.yml
and templates/_shared/vas_metrics.yml, extracts table references via regex,
validates against ALLOWED_TABLES in semantic.py, then writes the results back.

Usage:
    python scripts/extract_source_tables.py           # dry-run (show diff)
    python scripts/extract_source_tables.py --apply   # write YAML in place

Idempotent: re-running --apply on already-filled files produces no diff.
"""

from __future__ import annotations

import argparse
import re
import sys
from pathlib import Path

REPO_ROOT = Path(__file__).resolve().parent.parent
TEMPLATES_DIR = REPO_ROOT / "templates"
BACKEND_DIR = REPO_ROOT / "backend"

if str(BACKEND_DIR) not in sys.path:
    sys.path.insert(0, str(BACKEND_DIR))

try:
    import yaml
except ImportError:
    sys.exit("ERROR: pyyaml is required.  pip install pyyaml")

# ---------------------------------------------------------------------------
# Tables allowed by the SQL validator (mirrors backend/semantic.py)
# ---------------------------------------------------------------------------

def _load_allowed_tables() -> set[str]:
    semantic = (BACKEND_DIR / "semantic.py").read_text(encoding="utf-8")
    m = re.search(r"ALLOWED_TABLES\s*=\s*\[(.*?)\]", semantic, re.DOTALL)
    if not m:
        return set()
    tables: set[str] = set()
    for line in m.group(1).splitlines():
        stripped = line.strip()
        if not stripped or stripped.startswith("#"):
            continue
        # Extract the quoted string from lines like:  "table_name",
        name_match = re.match(r'["\']([a-zA-Z_][a-zA-Z0-9_]*)["\']', stripped)
        if name_match:
            tables.add(name_match.group(1))
    return tables


ALLOWED_TABLES: set[str] = _load_allowed_tables()

# ---------------------------------------------------------------------------
# Manual source_tables for metrics whose SQL fragments lack explicit FROM/JOIN
# (fragments, CTEs, or NULL expressions where regex can't extract tables).
# ---------------------------------------------------------------------------

MANUAL_OVERRIDES: dict[str, list[str]] = {
    # heavy_industry — formulas that omit FROM or use implicit multi-table joins
    "heavy_industry/margin":                  ["fact_project_finance"],
    "heavy_industry/billing_realization_rate": ["fact_contract_billing", "fact_project_finance"],
    "heavy_industry/contract_progress":        ["fact_contract_billing", "dim_contract"],
    "heavy_industry/project_progress_vs_plan": ["fact_project_finance"],
    "heavy_industry/backlog_value":            ["dim_contract", "fact_project_finance"],
    "heavy_industry/billing_gap":              ["fact_contract_billing", "dim_contract"],
    "heavy_industry/on_time_delivery_rate":    ["fact_project_finance", "dim_project"],
    "heavy_industry/projects_high_risk":       ["dim_project"],
    "heavy_industry/contracts_billing_deviation": ["dim_contract"],
    # commerce_logistics — cac has NULL expression; source is sales data
    "commerce_logistics/cac":                  ["fact_sales"],
    # channel_mix_shift_mom — CTE wraps fact_sales; list explicitly
    "commerce_logistics/channel_mix_shift_mom": ["fact_sales"],
    # VAS — doanh_thu_vas_vs_dieu_hanh uses CTE alias 'vas'; only real table is v_journal_entry_active
    "_shared/doanh_thu_vas_vs_dieu_hanh":      ["v_journal_entry_active"],
}

# ---------------------------------------------------------------------------
# Files to process
# ---------------------------------------------------------------------------

METRICS_FILES: list[tuple[str, Path]] = [
    ("heavy_industry",      TEMPLATES_DIR / "heavy_industry"      / "metrics.yml"),
    ("commerce_logistics",  TEMPLATES_DIR / "commerce_logistics"  / "metrics.yml"),
    ("real_estate_services",TEMPLATES_DIR / "real_estate_services"/ "metrics.yml"),
    ("_shared",             TEMPLATES_DIR / "_shared"             / "vas_metrics.yml"),
    ("mechanical_manufacturing", TEMPLATES_DIR / "mechanical_manufacturing" / "metrics.yml"),
]


# ---------------------------------------------------------------------------
# Table extraction
# ---------------------------------------------------------------------------

_FROM_JOIN_RE = re.compile(
    r"\b(?:FROM|JOIN)\s+([a-zA-Z_][a-zA-Z0-9_]*)",
    re.IGNORECASE,
)


def extract_tables_from_expr(expr: str | None) -> list[str]:
    """Return sorted unique table names found after FROM / JOIN keywords."""
    if not expr or str(expr).strip().upper() in ("NULL", "NONE", ""):
        return []
    found = _FROM_JOIN_RE.findall(str(expr))
    # Filter out SQL keywords that can appear after FROM (e.g. sub-selects using
    # parentheses) and CTEs that are defined inline.
    skip = {"select", "with", "where", "having", "group", "order", "limit", "union"}
    return sorted({t.lower() for t in found if t.lower() not in skip})


def resolve_source_tables(template: str, metric_name: str, expr: str | None) -> list[str]:
    """Return source_tables for a metric, using manual override where needed."""
    key = f"{template}/{metric_name}"
    if key in MANUAL_OVERRIDES:
        return MANUAL_OVERRIDES[key]
    tables = extract_tables_from_expr(expr)
    return tables


def validate_tables(tables: list[str], template: str, metric_name: str) -> list[str]:
    """Return list of unknown table names (not in ALLOWED_TABLES)."""
    return [t for t in tables if t not in ALLOWED_TABLES]


# ---------------------------------------------------------------------------
# YAML in-place rewrite (text-based to preserve formatting)
# ---------------------------------------------------------------------------

_APPROVAL_STATUS_RE = re.compile(r"^(\s*)approval_status:", re.MULTILINE)


def _build_source_tables_line(indent: str, tables: list[str]) -> str:
    if not tables:
        return f"{indent}source_tables: []\n"
    items = ", ".join(tables)
    return f"{indent}source_tables: [{items}]\n"


def insert_source_tables(yaml_text: str, metric_name: str, tables: list[str]) -> str:
    """Insert or replace source_tables: [...] before approval_status: for the
    given metric.  Works by finding the metric block via 'name: <metric_name>'
    and then locating the next 'approval_status:' within that block."""

    # Find the start of the metric block
    name_pattern = re.compile(
        r"(^  - name:\s*" + re.escape(metric_name) + r"\s*$)",
        re.MULTILINE,
    )
    name_match = name_pattern.search(yaml_text)
    if not name_match:
        return yaml_text  # metric not found; skip

    block_start = name_match.start()
    # Find the next metric block (or end of file) to scope our search
    next_metric = re.search(r"^  - name:", yaml_text[name_match.end():], re.MULTILINE)
    block_end = (name_match.end() + next_metric.start()) if next_metric else len(yaml_text)
    block = yaml_text[block_start:block_end]

    # Check if source_tables already exists in this block
    existing = re.search(r"^(\s*)source_tables:.*$", block, re.MULTILINE)
    if existing:
        # Replace existing line
        indent = existing.group(1)
        new_line = _build_source_tables_line(indent, tables)
        new_block = block[:existing.start()] + new_line + block[existing.end() + 1:]
        return yaml_text[:block_start] + new_block + yaml_text[block_end:]

    # Insert before approval_status:
    approval_match = re.search(r"^(\s*)approval_status:", block, re.MULTILINE)
    if not approval_match:
        return yaml_text  # can't find insertion point; skip

    indent = approval_match.group(1)
    new_line = _build_source_tables_line(indent, tables)
    insert_at = block_start + approval_match.start()
    return yaml_text[:insert_at] + new_line + yaml_text[insert_at:]


# ---------------------------------------------------------------------------
# Main
# ---------------------------------------------------------------------------

def process_file(
    template: str,
    fpath: Path,
    apply: bool,
) -> tuple[int, int, list[str]]:
    """Process one metrics.yml.  Returns (updated_count, skipped_count, warnings)."""
    data = yaml.safe_load(fpath.read_text(encoding="utf-8"))
    metrics: list[dict] = data.get("metrics", [])
    yaml_text = fpath.read_text(encoding="utf-8")

    updated = 0
    skipped = 0
    warnings: list[str] = []

    for m in metrics:
        name = m.get("name", "")
        formula = m.get("formula", {})
        expr = formula.get("expression", "") if isinstance(formula, dict) else str(formula or "")

        existing = m.get("source_tables")

        # Skip metrics that already have source_tables — treat as authoritative
        # (mechanical_manufacturing metrics were hand-curated; preserve them).
        if existing is not None:
            skipped += 1
            continue

        proposed = resolve_source_tables(template, name, expr)

        # Validate
        unknown = validate_tables(proposed, template, name)
        if unknown:
            warnings.append(
                f"  WARNING {template}/{name}: unknown tables {unknown} — please add to ALLOWED_TABLES"
            )

        print(f"  [{template}/{name}]  None  →  {proposed!r}")
        updated += 1

        if apply:
            yaml_text = insert_source_tables(yaml_text, name, proposed)

    if apply and updated:
        fpath.write_text(yaml_text, encoding="utf-8")
        print(f"  ✓ wrote {fpath.name} ({updated} metrics updated)")

    return updated, skipped, warnings


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--apply", action="store_true",
                        help="Write changes to YAML files (default: dry-run)")
    parser.add_argument("--template", default=None,
                        help="Process only this template slug (default: all)")
    args = parser.parse_args()

    print(f"Mode: {'APPLY' if args.apply else 'DRY-RUN'}")
    print(f"ALLOWED_TABLES loaded: {len(ALLOWED_TABLES)} entries\n")

    total_updated = total_skipped = 0
    all_warnings: list[str] = []

    for template, fpath in METRICS_FILES:
        if args.template and template != args.template:
            continue
        if not fpath.exists():
            print(f"SKIP {fpath} (not found)")
            continue
        print(f"Processing {template} ({fpath.name})")
        upd, skp, warns = process_file(template, fpath, args.apply)
        total_updated += upd
        total_skipped += skp
        all_warnings.extend(warns)
        print()

    print(f"Summary: {total_updated} updated, {total_skipped} already correct")
    if all_warnings:
        print("\nWarnings:")
        for w in all_warnings:
            print(w)
        return 1
    return 0


if __name__ == "__main__":
    sys.exit(main())
