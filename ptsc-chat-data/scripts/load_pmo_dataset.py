"""Load the customer PMO task-tracking dataset into the local Postgres `public` schema.

One-off local test helper for the `pmo_task_tracking` template. The `default`
pilot org reads its data-plane tables from `public` (see postgres_pool.acquire:
org_id == "default" -> SET search_path TO public), so this loads a flat
`public.fact_dtl_obt_task` table straight from the Trino JSON export.

Usage:
    ../.venv/bin/python scripts/load_pmo_dataset.py "/path/to/[TRINO] Admin - fact_dtl_obt_task ....json"

    # DATABASE_URL is read from the environment, else from ptsc-chat-data/.env
    # (falls back to the local docker Postgres DSN).

Idempotent: drops and recreates the table on every run.
"""

from __future__ import annotations

import json
import os
import sys
from pathlib import Path

import psycopg

REPO_ROOT = Path(__file__).resolve().parents[1]
DEFAULT_DSN = "postgresql://ptsc:ptsc@localhost:5432/ptsc_ai"
sys.path.insert(0, str(REPO_ROOT / "backend"))

from pmo_normalize import derive  # noqa: E402

# Columns pulled from the export, in load order. `leader_name` / `due_date_adjust`
# are 100% NULL in THIS sample but exist in the customer's real feed — kept so the
# schema stays feed-compatible. `is_overdue` is derived, not copied.
SOURCE_COLUMNS = [
    "subtask_code", "task_code", "updated_at",
    "task_type_code", "task_type_name", "task_group_code", "task_group_name",
    "lead_department", "cooperating_department", "leader_name",
    "task_name", "task_description", "subtask_name", "subtask_description",
    "deliverables_output",
    "task_status", "task_force_status", "progress_status",
    "planned_completion_date", "due_date", "due_date_adjust", "incurred_period",
    "execution_summary", "task_result", "next_plan", "overdue_reason",
    "proposed_recommendation", "dept_comment", "task_note",
    "task_force_comments", "note_meeting",
    "reporting_month", "reporting_quarter", "reporting_year",
]

def _resolve_dsn() -> str:
    dsn = os.environ.get("DATABASE_URL")
    if dsn:
        return dsn
    env_path = REPO_ROOT / ".env"
    if env_path.exists():
        for line in env_path.read_text(encoding="utf-8").splitlines():
            line = line.strip()
            if line.startswith("DATABASE_URL="):
                return line.split("=", 1)[1].strip().strip('"').strip("'")
    return DEFAULT_DSN


def _norm(value: object) -> object:
    if value is None:
        return None
    if isinstance(value, str):
        stripped = value.strip()
        return stripped or None
    return str(value)


def _is_overdue(*texts: object) -> int:
    """Overdue when the text 'Quá hạn' appears in due_date OR due_date_adjust
    (mirrors the customer's vw_obt_task_clean derivation)."""
    for t in texts:
        if isinstance(t, str) and "quá hạn" in t.lower():
            return 1
    return 0


def main() -> int:
    if len(sys.argv) < 2:
        print(__doc__)
        return 2
    json_path = Path(sys.argv[1]).expanduser()
    if not json_path.exists():
        print(f"ERROR: file not found: {json_path}")
        return 2

    payload = json.loads(json_path.read_text(encoding="utf-8"))
    rows = payload.get("fact_dtl_obt_task")
    if not isinstance(rows, list) or not rows:
        print("ERROR: JSON has no non-empty 'fact_dtl_obt_task' array")
        return 2

    snapshots = {_norm(r.get("updated_at")) for r in rows}
    if len(snapshots) != 1:
        print(f"ERROR: file chứa {len(snapshots)} kỳ cập nhật {sorted(snapshots, key=str)} — nạp từng kỳ một")
        return 2

    derived_columns = [
        "overdue_since", "days_overdue", "origin_kind", "origin_period", "origin_age_months", "unit_type",
    ]
    insert_cols = SOURCE_COLUMNS + ["is_overdue", *derived_columns]
    placeholders = ", ".join(["%s"] * len(insert_cols))
    insert_sql = (
        f"INSERT INTO public.fact_dtl_obt_task ({', '.join(insert_cols)}) "
        f"VALUES ({placeholders})"
    )

    records = []
    deadline_records = []
    origin_counts: dict[str, int] = {}
    rows_without_dated_part = 0
    seen: set[str] = set()
    for raw in rows:
        code = _norm(raw.get("subtask_code"))
        if not code or code in seen:
            # subtask_code is the PK; skip blanks/dupes defensively
            continue
        seen.add(code)
        base = {col: _norm(raw.get(col)) for col in SOURCE_COLUMNS}
        base["is_overdue"] = _is_overdue(raw.get("due_date"), raw.get("due_date_adjust"))
        full, parts = derive(base)
        records.append([full[col] for col in insert_cols])
        deadline_records.extend(parts)
        if not any(part.get("due_date") for part in parts):
            rows_without_dated_part += 1
        kind = str(full.get("origin_kind") or "NULL")
        origin_counts[kind] = origin_counts.get(kind, 0) + 1

    dsn = _resolve_dsn()
    safe_dsn = dsn.split("@")[-1] if "@" in dsn else dsn
    print(f"Connecting to Postgres at {safe_dsn} ...")
    with psycopg.connect(dsn, autocommit=False) as conn:
        with conn.cursor() as cur:
            cur.execute("SET search_path TO public")
            cur.execute("DROP TABLE IF EXISTS fact_dtl_obt_task_deadline, fact_dtl_obt_task")
            cur.execute((REPO_ROOT / "templates" / "pmo_task_tracking" / "schema.sql").read_text(encoding="utf-8"))
            cur.executemany(insert_sql, records)
            cur.executemany(
                "INSERT INTO public.fact_dtl_obt_task_deadline "
                "(subtask_code, task_code, part_no, due_kind, due_date, due_quarter, is_overdue_part, days_to_due) "
                "VALUES (%s, %s, %s, %s, %s, %s, %s, %s)",
                [
                    (
                        part["subtask_code"], part["task_code"], part["part_no"], part["due_kind"],
                        part["due_date"], part["due_quarter"], part["is_overdue_part"], part["days_to_due"],
                    )
                    for part in deadline_records
                ],
            )
            # Loader-owned history. NOT in ALLOWED_TABLES until the trend feature
            # (post-pilot); it is retained for future multi-snapshot work only.
            cur.execute("CREATE TABLE IF NOT EXISTS public.pmo_task_snapshot_history (LIKE public.fact_dtl_obt_task)")
            cur.execute("ALTER TABLE public.pmo_task_snapshot_history DROP CONSTRAINT IF EXISTS pmo_task_snapshot_history_pkey")
            cur.execute("DELETE FROM public.pmo_task_snapshot_history WHERE updated_at = %s", (next(iter(snapshots)),))
            cur.execute(
                "INSERT INTO public.pmo_task_snapshot_history "
                "SELECT * FROM public.fact_dtl_obt_task"
            )
            cur.execute("SELECT COUNT(*), SUM(is_overdue) FROM public.fact_dtl_obt_task")
            total, overdue = cur.fetchone()
            # Mark the `default` pilot workspace as data-ready so the app's
            # "Workspace chưa setup xong / Import dữ liệu" banner clears — this
            # data is loaded directly, not through the import wizard.
            cur.execute(
                """
                UPDATE public.orgs
                   SET active_imported_at = now(),
                       setup_step = 'ready'
                 WHERE org_id = 'default'
                """
            )
            marked_ready = cur.rowcount
        conn.commit()

    task_count = len({r[1] for r in records})
    print(
        f"Loaded {total} rows / {task_count} tasks / {len(deadline_records)} deadline parts "
        f"({rows_without_dated_part} rows without a dated part); {overdue} flagged overdue."
    )
    print("origin_kind: " + " · ".join(f"{kind} {origin_counts[kind]}" for kind in sorted(origin_counts)))
    if marked_ready:
        print("Marked org 'default' as data-ready (active_imported_at set).")
    else:
        print("Note: org 'default' not found — seed it before querying (see docs).")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
