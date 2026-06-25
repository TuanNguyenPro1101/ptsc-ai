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

EXCLUDED_BACKEND_FILES = {
    BACKEND / "control_plane_tables.py",
    BACKEND / "control_plane_guard.py",
}

POSTGRES_HINTS = (
    "%s",
    "::jsonb",
    "TIMESTAMPTZ",
    "BIGSERIAL",
    "public.",
    "RETURNING",
)


def _backend_files() -> list[Path]:
    files: list[Path] = []
    for path in sorted(BACKEND.rglob("*.py")):
        if path in EXCLUDED_BACKEND_FILES:
            continue
        if "__pycache__" in path.parts:
            continue
        files.append(path)
    return files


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


def _find_unqualified_literals(path: Path) -> list[str]:
    offenders: list[str] = []
    for sql in _postgres_sql_literals(path, CONTROL_PLANE_TABLES):
        lowered = sql.lower()
        for table in CONTROL_PLANE_TABLES:
            if table not in lowered:
                continue
            for pattern in _unqualified_patterns(table):
                if pattern.search(sql):
                    offenders.append(f"{table}: {sql.strip()[:220]}")
                    break
    return offenders


def _pins_public_search_path(source: str) -> bool:
    return "SET search_path TO public" in source


def _uses_acquire_public(source: str) -> bool:
    return "acquire_public(" in source


def _uses_bare_acquire(source: str) -> bool:
    return bool(re.search(r"\b(?:with|return)\s+acquire\(", source))


def test_control_plane_postgres_paths_pin_public() -> None:
    offenders: list[str] = []
    for path in _backend_files():
        source = path.read_text(encoding="utf-8")
        if not _postgres_sql_literals(path, CONTROL_PLANE_TABLES):
            continue
        if _uses_acquire_public(source) or _pins_public_search_path(source):
            continue
        if _uses_bare_acquire(source) and _find_unqualified_literals(path):
            offenders.append(
                f"{path.relative_to(ROOT)} uses acquire() on a control-plane Postgres path without acquire_public() or SET search_path TO public"
            )
    assert not offenders, "\n".join(offenders)


def test_control_plane_postgres_sql_is_public_qualified() -> None:
    offenders: list[str] = []
    for path in _backend_files():
        source = path.read_text(encoding="utf-8")
        if _pins_public_search_path(source):
            continue
        for finding in _find_unqualified_literals(path):
            offenders.append(f"{path.relative_to(ROOT)} has unqualified Postgres SQL for {finding}")
    assert not offenders, "\n".join(offenders)
