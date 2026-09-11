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

DDL = """
DROP TABLE IF EXISTS public.fact_dtl_obt_task;
CREATE TABLE public.fact_dtl_obt_task (
    subtask_code            TEXT PRIMARY KEY,
    task_code               TEXT NOT NULL,
    updated_at              TEXT,
    task_type_code          TEXT,
    task_type_name          TEXT,
    task_group_code         TEXT,
    task_group_name         TEXT,
    lead_department         TEXT,
    cooperating_department  TEXT,
    leader_name             TEXT,
    task_name               TEXT,
    task_description        TEXT,
    subtask_name            TEXT,
    subtask_description     TEXT,
    deliverables_output     TEXT,
    task_status             TEXT,
    task_force_status       TEXT,
    progress_status         TEXT,
    planned_completion_date TEXT,
    due_date                TEXT,
    due_date_adjust         TEXT,
    is_overdue              INTEGER NOT NULL DEFAULT 0,
    incurred_period         TEXT,
    execution_summary       TEXT,
    task_result             TEXT,
    next_plan               TEXT,
    overdue_reason          TEXT,
    proposed_recommendation TEXT,
    dept_comment            TEXT,
    task_note               TEXT,
    task_force_comments     TEXT,
    note_meeting            TEXT,
    reporting_month         TEXT,
    reporting_quarter       TEXT,
    reporting_year          TEXT
);
CREATE INDEX idx_obt_task_code       ON public.fact_dtl_obt_task (task_code);
CREATE INDEX idx_obt_lead_department ON public.fact_dtl_obt_task (lead_department);
CREATE INDEX idx_obt_task_group      ON public.fact_dtl_obt_task (task_group_name);
CREATE INDEX idx_obt_task_type       ON public.fact_dtl_obt_task (task_type_code);
CREATE INDEX idx_obt_is_overdue      ON public.fact_dtl_obt_task (is_overdue);
CREATE INDEX idx_obt_incurred_period ON public.fact_dtl_obt_task (incurred_period);
"""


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

    insert_cols = SOURCE_COLUMNS + ["is_overdue"]
    placeholders = ", ".join(["%s"] * len(insert_cols))
    insert_sql = (
        f"INSERT INTO public.fact_dtl_obt_task ({', '.join(insert_cols)}) "
        f"VALUES ({placeholders})"
    )

    records = []
    seen: set[str] = set()
    for raw in rows:
        code = _norm(raw.get("subtask_code"))
        if not code or code in seen:
            # subtask_code is the PK; skip blanks/dupes defensively
            continue
        seen.add(code)
        values = [_norm(raw.get(col)) for col in SOURCE_COLUMNS]
        values.append(_is_overdue(raw.get("due_date"), raw.get("due_date_adjust")))
        records.append(values)

    dsn = _resolve_dsn()
    safe_dsn = dsn.split("@")[-1] if "@" in dsn else dsn
    print(f"Connecting to Postgres at {safe_dsn} ...")
    with psycopg.connect(dsn, autocommit=False) as conn:
        with conn.cursor() as cur:
            cur.execute(DDL)
            cur.executemany(insert_sql, records)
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

    print(f"Loaded {total} rows into public.fact_dtl_obt_task ({overdue} flagged overdue).")
    if marked_ready:
        print("Marked org 'default' as data-ready (active_imported_at set).")
    else:
        print("Note: org 'default' not found — seed it before querying (see docs).")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
