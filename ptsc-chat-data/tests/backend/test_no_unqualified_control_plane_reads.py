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


# A bare ``acquire(`` call (NOT ``acquire_public(`` — the ``_`` after ``acquire``
# blocks the ``\s*\(`` match).
_BARE_ACQUIRE_CALL_RE = re.compile(r"\bacquire\s*\(")


def _functions_with_unpinned_bare_acquire(path: Path, source: str) -> list[str]:
    """Functions that open a bare ``acquire(`` connection without pinning public.

    This is what makes the per-file exemption *earned* rather than *assumed*: a
    file is only safe to leave unqualified if EVERY connection it opens is pinned
    to ``public`` (either via ``acquire_public`` or a ``SET search_path TO public``
    in the same scope, as ``document_store._connect`` does). A file that contains
    the magic pin string in one helper but opens an unpinned bare ``acquire`` in
    another function is NOT safe — that mixed case is the escape hatch we close.
    """
    offenders: list[str] = []
    for node in ast.walk(ast.parse(source)):
        if not isinstance(node, (ast.FunctionDef, ast.AsyncFunctionDef)):
            continue
        seg = ast.get_source_segment(source, node) or ""
        if _BARE_ACQUIRE_CALL_RE.search(seg) and "SET search_path TO public" not in seg:
            offenders.append(node.name)
    return offenders


def _safely_pins_public(path: Path, source: str) -> bool:
    """True only when the file pins ``public`` on EVERY control-plane connection.

    Earned exemption: it must declare the pin (acquire_public or the SET string)
    AND have zero functions that open an unpinned bare ``acquire``.
    """
    declares_pin = _uses_acquire_public(source) or _pins_public_search_path(source)
    return declares_pin and not _functions_with_unpinned_bare_acquire(path, source)


def test_control_plane_postgres_paths_pin_public() -> None:
    offenders: list[str] = []
    for path in _backend_files():
        source = path.read_text(encoding="utf-8")
        if not _postgres_sql_literals(path, CONTROL_PLANE_TABLES):
            continue
        if _safely_pins_public(path, source):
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
        if _safely_pins_public(path, source):
            continue
        for finding in _find_unqualified_literals(path):
            offenders.append(f"{path.relative_to(ROOT)} has unqualified Postgres SQL for {finding}")
    assert not offenders, "\n".join(offenders)


def test_qualification_exemption_is_earned_not_assumed(tmp_path: Path) -> None:
    """The per-file exemption must NOT be grantable by a stray pin string alone.

    A dual-dialect file that routes every connection through a public-pinning
    helper (``document_store._connect`` style) is exempt; a file that pins in one
    helper but opens an unpinned bare ``acquire`` elsewhere is NOT — that mixed
    case used to slip through the old per-file substring check.
    """
    safe = tmp_path / "safe_store.py"
    safe.write_text(
        "def _connect():\n"
        "    with acquire(url) as conn:\n"
        "        conn.execute('SET search_path TO public')\n"
        "        yield conn\n"
        "def read():\n"
        "    with _connect() as conn:\n"
        "        conn.execute('SELECT 1 FROM documents WHERE tenant_id = %s')\n",
        encoding="utf-8",
    )
    mixed = tmp_path / "mixed_store.py"
    mixed.write_text(
        "def _safe():\n"
        "    with acquire(url) as conn:\n"
        "        conn.execute('SET search_path TO public')\n"
        "        yield conn\n"
        "def _leaky():\n"
        "    with acquire(url) as conn:\n"
        "        return conn.execute('SELECT 1 FROM documents WHERE tenant_id = %s')\n",
        encoding="utf-8",
    )
    assert _safely_pins_public(safe, safe.read_text(encoding="utf-8"))
    assert not _safely_pins_public(mixed, mixed.read_text(encoding="utf-8"))
    assert _functions_with_unpinned_bare_acquire(mixed, mixed.read_text(encoding="utf-8")) == ["_leaky"]
