"""CI guard: control-plane Postgres stores must pin ``public`` and qualify tables.

This catches the "tenant search_path leak" bug class before it reaches prod:
an unqualified read/write against a control-plane table on a pooled tenant
connection silently resolves to the tenant-schema shadow instead of ``public``.
"""

from __future__ import annotations

import ast
import re
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
BACKEND = ROOT / "backend"
if str(BACKEND) not in sys.path:
    sys.path.insert(0, str(BACKEND))

from control_plane_tables import CONTROL_PLANE_TABLES  # noqa: E402

STORE_TABLES = {
    BACKEND / "artifact_store.py": (
        "artifacts",
        "artifact_content",
        "artifact_evidence",
        "artifact_lineage",
    ),
    BACKEND / "org_memory_store.py": (
        "org_memory",
        "org_memory_seed_state",
    ),
    BACKEND / "operational_store.py": (
        "audit_log",
        "feedback",
        "demo_ip_usage",
        "pilot_user_policy",
        "briefing_schedule",
        "briefing_run",
        "briefing_delivery",
    ),
    BACKEND / "briefing_store.py": (
        "briefing_schedule",
        "briefing_run",
        "briefing_delivery",
    ),
    BACKEND / "user_memory_store.py": ("user_memory",),
    BACKEND / "import_mapping_store.py": ("import_mapping_plans",),
    BACKEND / "feature_settings_store.py": ("org_feature_settings",),
    BACKEND / "routers" / "sessions.py": ("chat_sessions",),
}

POSTGRES_HINTS = (
    "%s",
    "::jsonb",
    "TIMESTAMPTZ",
    "BIGSERIAL",
    "public.",
    "RETURNING",
)


def _string_literals(path: Path) -> list[str]:
    module = ast.parse(path.read_text(encoding="utf-8"))
    values: list[str] = []
    for node in ast.walk(module):
        if isinstance(node, ast.Constant) and isinstance(node.value, str):
            values.append(node.value)
    return values


def _postgres_sql_literals(path: Path, tables: tuple[str, ...]) -> list[str]:
    literals: list[str] = []
    for value in _string_literals(path):
        lowered = value.lower()
        if not any(table in lowered for table in tables):
            continue
        if any(hint.lower() in lowered for hint in POSTGRES_HINTS):
            literals.append(value)
    return literals


def _unqualified_patterns(table: str) -> list[re.Pattern[str]]:
    escaped = re.escape(table)
    return [
        re.compile(rf"(?is)\bFROM\s+(?!public\.){escaped}\b"),
        re.compile(rf"(?is)\bJOIN\s+(?!public\.){escaped}\b"),
        re.compile(rf"(?is)\bINSERT\s+INTO\s+(?!public\.){escaped}\b"),
        re.compile(rf"(?is)\bUPDATE\s+(?!public\.){escaped}\b"),
        re.compile(rf"(?is)\bDELETE\s+FROM\s+(?!public\.){escaped}\b"),
        re.compile(rf"(?is)\bALTER\s+TABLE\s+(?!public\.){escaped}\b"),
        re.compile(rf"(?is)\bCREATE\s+TABLE\s+IF\s+NOT\s+EXISTS\s+(?!public\.){escaped}\b"),
        re.compile(rf"(?is)\bREFERENCES\s+(?!public\.){escaped}\b"),
    ]


def test_control_plane_stores_use_acquire_public() -> None:
    offenders: list[str] = []
    for path in STORE_TABLES:
        source = path.read_text(encoding="utf-8")
        if "acquire_public(" not in source:
            offenders.append(f"{path.relative_to(ROOT)} missing acquire_public()")
        if re.search(r"\b(?:with|return)\s+acquire\(", source):
            offenders.append(f"{path.relative_to(ROOT)} still uses acquire() on Postgres path")
    assert not offenders, "\n".join(offenders)


def test_control_plane_postgres_sql_is_public_qualified() -> None:
    offenders: list[str] = []
    for path, tables in STORE_TABLES.items():
        for sql in _postgres_sql_literals(path, tables):
            for table in tables:
                for pattern in _unqualified_patterns(table):
                    if pattern.search(sql):
                        offenders.append(
                            f"{path.relative_to(ROOT)} has unqualified Postgres SQL for {table}: {sql.strip()[:220]}"
                        )
                        break
    assert not offenders, "\n".join(offenders)


def test_store_tables_are_in_control_plane_registry() -> None:
    """Every per-store control-plane table must be in the single-source registry
    (control_plane_tables.CONTROL_PLANE_TABLES) — so the runtime detector, the DDL
    event trigger and the sweep all cover the same set. See ADR-019."""
    registry = set(CONTROL_PLANE_TABLES)
    declared = {table for tables in STORE_TABLES.values() for table in tables}
    missing = sorted(declared - registry)
    assert not missing, f"store tables not in CONTROL_PLANE_TABLES registry: {missing}"
