# 16 · Dev Brief — PMO task-tracking P1 (finish P1 before the PTSC pilot)

**Date:** 2026-09-12 · **Author:** CTO · **For:** dev (the session that shipped brief 15 / `c3bbf17`)

> **For agentic workers:** execute task-by-task (superpowers:executing-plans or subagent-driven-development). Steps use `- [ ]` checkboxes. Every task is TDD: write the failing test, watch it fail, implement, watch it pass, commit.

**Goal:** every item of the PMO golden set passes (`--strict-all`: **70/70**), and the three things PTSC's PMO users actually do before a *giao ban* work end to end: find what is late / carried over / unexplained, read what each unit reported, and produce a per-Ban meeting report.

**Architecture:** four layers, all PMO-gated.
1. **Load time** (new `backend/pmo_normalize.py`): parse the free-text `due_date` / `incurred_period` / `lead_department` into derived columns plus one child table of deadline parts. Raw columns stay untouched. Query SQL never parses text.
2. **Planner**: a P1 tag parser runs before the P0 detectors and *consumes* the phrases it handles, so the two layers can't cross-fire. Ratios get an explicit numerator/population rule.
3. **Narrative**: scope-first stays. It adds ratio fractions, snapshot-date anchors, and the Khung-report wording for M/PS/C.
4. **Features**: a meeting-report artifact, and two LLM surfaces (content summary, report review) that ship **flag-off**.

**Spec / evidence:**
- The CTO review of 2026-09-11, section "P1: thứ khách thật sự cần". All 7 items are covered here.
- The handback review of 2026-09-12. It found a new silent-wrong class on the LLM fallthrough (Task 2).
- Golden set [templates/pmo_task_tracking/eval_golden_set.jsonl](../ptsc-chat-data/templates/pmo_task_tracking/eval_golden_set.jsonl): **70 items, 37 P0 / 33 P1**. CTO-edited, see Task 0.
- Eval runner [tests/eval/pmo_task_tracking_eval.py](../ptsc-chat-data/tests/eval/pmo_task_tracking_eval.py). New: `--strict-all`, plus two filler phrases in the vocab gate.
- Customer documents in `~/Downloads/PTSC-HDP26/`:
  - `1.1. Khung báo cáo giao ban CQTCT.docx`. Its Ghi chú section is quoted in D7.
  - `2.2. Hướng dẫn Khung báo cáo .pdf`.

---

## ⛔ Read first — non-negotiables

- **TARGET BRANCH: `feature/pmo-task-tracking`** (HEAD `c3bbf17`). **PR #36 was closed by the owner on 2026-09-12.** The PMO template is a PTSC-only build and **never merges into `v7-fast-track`**. Do **not** open a PR into v7. Hand back by pushing the branch and posting the handback note (Task 15). When v7 moves, the CTO merges v7 **into** this branch, never the reverse. **Only Part B** (end of this brief) targets v7, on its own branch.
- **Golden set and eval are CTO-owned.** Task 0 commits them unchanged (md5 in Task 0). Never edit an `expected`, a `reference_sql`, or the grader to make an item pass. If you think an item is wrong, say so in the handback.
- **Never commit customer data or stray outputs:** the Trino JSON export, `backend/docs/`, `docs/demo-9q-local-verify*.json`, `docs/demo-results/*` from local eval runs, `.claude/`.
- No Stripe files. Never `--no-verify`, never amend, never force-push. Commit trailer: `Co-Authored-By: Claude Opus 5 <noreply@anthropic.com>`.
- **One cache bump for the branch:** `CACHE_KEY_VERSION = "sql-v109-pmo-p1-normalized"`. `rm -rf ptsc-chat-data/.cache/` before every eval run.
- **PMO-gated by default.** Every change sits behind `get_current_org_template() == "pmo_task_tracking"` or a `pmo_*` tag. Changes to shared behaviour go under "Shared changes" in the handback, each with a guard test in `tests/backend/test_pmo_shared_changes.py`.
- **LLM surfaces that read PTSC report text ship with their flag OFF** (D6). Code, tests and docs land. Turning a flag on is the owner's call.
- **Never monkeypatch the function under test.** Mock only the LLM client.
- **Backend has no hot reload locally.** Kill by port and restart ([local-dev-mac.md](../ptsc-chat-data/docs/runbook/local-dev-mac.md)). **Re-run the loader** after Task 1 lands: `python scripts/load_pmo_dataset.py "<Trino JSON>"`.
- **Gates before hand-back** (from `ptsc-chat-data/`). These correct brief 15, whose PG-lane recipe wiped the loaded PMO dataset:
  1. `ruff check backend/ tests/ scripts/ --select E,F,W --ignore E501,E402`
  2. `pytest tests/backend -q` (baseline **1922 passed / 26 skipped**)
  3. **Postgres lane on a clean checkout and a throwaway DB. Do NOT `docker compose down -v`; that wipes the dataset:**
     ```bash
     git worktree add --detach /tmp/pmo-pg HEAD
     docker run -d --rm --name orca-pg-lane -e POSTGRES_DB=ptsc_ai -e POSTGRES_USER=ptsc -e POSTGRES_PASSWORD=ptsc -p 55432:5432 --tmpfs /var/lib/postgresql/data -v /tmp/pmo-pg/ptsc-chat-data/infra/postgres/init:/docker-entrypoint-initdb.d:ro pgvector/pgvector:pg16
     # wait until `docker logs orca-pg-lane` shows "ready to accept connections" twice
     cd /tmp/pmo-pg/ptsc-chat-data && DATABASE_URL=postgresql://ptsc:ptsc@localhost:55432/ptsc_ai <repo>/.venv/bin/python -m pytest tests/backend -m postgres -q
     docker stop orca-pg-lane && git worktree remove --force /tmp/pmo-pg
     ```
     Baseline **116 passed**. The clean worktree has no `.env`, same as CI.
  4. `python scripts/check_schema_sync.py --all`
  5. `python scripts/verify_demo_9q_local.py` → 9/9
  6. **Mechanical eval, scoped.** The script sets no request context, so on this Mac it runs against the local `default` org's template, which is PMO, and reports 3/25. Run it wrapped in `request_context_scope(RequestContext(org_id="mechanical_manufacturing"))` → 25/25. A wrapper is in Part B.
  7. `cd frontend && npm run test:run && npm run build`, **under Node 20 or 22**. Node 26's own `localStorage` global breaks jsdom and gives 16 false failures. Use `eval "$(fnm env)" && fnm exec --using=v22.18.0 npm run test:run`.
  8. **`python tests/eval/pmo_task_tracking_eval.py --strict-all` → 70/70**, with the dataset reloaded by the new loader and a fresh cache.

## Context — what is still missing for the customer

Baseline on `c3bbf17` with the new golden set, measured by the CTO on 2026-09-12 with a fresh BE and cleared cache: **P0 37/37, P1 4/33.**

The P0 work made the numbers trustworthy. P1 is where the product earns the pilot. Ban KHĐT and Tổ công tác spend the days before each *giao ban* doing four things by hand:
1. Chasing units that haven't explained overdue items. The Khung makes that explanation mandatory. **51 of 54 overdue tasks have no explanation.**
2. Finding what has been carried over from old meetings. **The oldest item dates from GB-06/2018, 98 months ago.**
3. Checking deadlines that already passed but weren't flagged. **39 tasks.**
4. Assembling a per-Ban report in the Khung layout.

Every one of those is a question ORCA answers wrong or not at all today.

## Decisions

- **D1** (from brief 15, **still pending owner confirmation with Ban KHĐT**): "nhiệm vụ" = `task_code` (389). "Nhiệm vụ thành phần / hạng mục" = row (461).
- **D4 — normalize at load, never in query SQL.**
  - Derived columns and the `fact_dtl_obt_task_deadline` child table are written by `backend/pmo_normalize.py`, called from the loader. The future import path (brief 17) will call it too.
  - Raw columns are kept verbatim.
  - Golden `reference_sql` uses **raw** columns wherever a regex can express the rule, so a normalizer bug cannot hide behind itself. Items it can't express carry a CTO-computed static list, marked in their `note`.
- **D5 — Cơ quan Tổng công ty vs Đơn vị thành viên** (`unit_type`).
  - Cơ quan Tổng công ty: every `lead_department` starting "Ban ", plus `Phòng Văn phòng` and `Công ty mẹ PTSC`.
  - Đơn vị thành viên: everything else.
  - On the snapshot that gives 11 values / 180 tasks vs 16 values / 209 tasks.
  - **The classification of `Công ty mẹ PTSC` and `Phòng Văn phòng` is pending owner confirmation.** Keep the mapping in one dict (`UNIT_CO_QUAN`).
  - Plain "ban" / "đơn vị chủ trì" keep meaning *every* `lead_department`. S1, C8, F4 must not move.
- **D6 — no PTSC report text reaches an external LLM without the owner's sign-off.**
  - `PMO_CONTENT_SUMMARY_ENABLED` and `REPORT_REVIEW_ENABLED` both default `False`.
  - Deterministic PMO answers already stay off the LLM (fast path ≤ 100 rows). Keep it that way.
- **D7 — "kỳ này" = the Khung code `M`.**
  - The Khung's Ghi chú: *M: Mới nêu ra tại cuộc họp lần này; PS: Phát sinh thêm từ cuộc họp liền trước; C: Có từ cuộc họp cũ (C-01/2026)*. The data uses `GB-mm/yyyy` with the same meaning as `C-`.
  - E1 = 36 tasks coded `M`. The answer must also state that 10 tasks carry the meeting code of the snapshot month (`GB-08/2026`), so the reader can reconcile.
  - `origin_kind`: `M` / `PS` only when the cell is exactly that code. `C` when it contains any dated `GB-`/`C-` token, using the earliest one. `KHAC` otherwise; there is 1 row, `i) ii) PS / iii) M`.
- **D8 — a row with several deadline parts matches if ANY part matches.**
  - 56 of 461 rows have 2+ parts, e.g. `i) 31/12/2026 ii) Quá hạn (31/5/2026) iii) …`.
  - Rows with no dated part are excluded from deadline filters: `Thường xuyên`, `Hằng tháng`, `Liên tục`, `Đóng`, `Theo tiến độ`, or empty. That is 197 rows. The scope note says so.
- **D9 — relative time is anchored on the snapshot date (`updated_at`, 2026-08-21), never on today.** Every relative answer says *"tính đến ngày cập nhật 21/08/2026"*.
  - "N tháng" = N × 30 days.
  - "Quá hạn lâu nhất" = earliest date inside `Quá hạn (…)`. That is 30/06/2025 (≡ Q2/2025), 417 days, 6 tasks.
- **D10 — ratio numerator / population rule.** Implemented by `pmo_ratio_roles`, verified on 13 phrasings.
  - A condition written between "tỷ lệ" and the noun "nhiệm vụ" is the numerator; everything after the noun is population. Examples: "tỷ lệ **hoàn thành** nhiệm vụ trọng tâm", "tỷ lệ **quá hạn** của nhiệm vụ trọng tâm".
  - Otherwise the **last** condition is the numerator and earlier ones are population: "tỷ lệ nhiệm vụ quá hạn **đã có giải trình**" = 3/54, not 13,9%.
  - Explicit "trong (các) nhiệm vụ X" / "trên tổng số nhiệm vụ X" makes X the population.
  - Department / group names are always population.
- **D11 — `fact_dtl_obt_task` holds exactly one snapshot.**
  - The loader replaces it, and appends raw rows to a loader-owned `pmo_task_snapshot_history` table.
  - That table is **not** in `ALLOWED_TABLES`, so it never reaches chat until the trend feature exists.
  - This makes "every count multiplies by the number of periods" impossible by construction, the same lesson as pre-aggregating billing. The loader refuses a file that holds more than one `updated_at`.

## Root causes (verified 2026-09-12 on `c3bbf17`)

| Golden items | Symptom | Root cause |
|---|---|---|
| N6, N8 (and any PMO question that reaches the LLM) | "Tình hình nhiệm vụ 2026-245?" → columns `work_package_name`, `contract_progress`, `project_risk_score`; narrative *"Gói công việc … theo tiến độ billing"*, counts rendered as % | `build_query_plan` sends the LLM planner `allowed_dimensions = VALID_DIMENSIONS` (heavy `REGISTRY` ∪ every template) and `allowed_kpis = get_allowed_metrics()` (heavy `KPI_KEYWORDS` ∪ …) ([planner.py:1735](../ptsc-chat-data/backend/planner.py:1735)). The LLM picks heavy fields, the SQL step aliases PMO columns to them, and the insight LLM narrates in heavy vocabulary. The `unit_name → "ban chủ trì"` label overrides in `semantic.py` were treating this symptom. **Heavy-first class instance.** |
| N5–N8 | a task code is ignored → 100 unfiltered rows, or the LLM path | no code detector in `_pmo_heuristic_plan` |
| Q1, Q4 | "chưa cập nhật trạng thái" → 389 / wrong per-Ban values | no `task_status IS NULL` filter |
| Q2, Q5 | "quá hạn nhưng chưa giải trình lý do" → a 61-row detail list; the explanation filter is never applied | "lý do" triggers `content=reason` (→ `detail`), and there is no explanation filter at all |
| Q3, R1–R4 | "tỷ lệ nhiệm vụ quá hạn đã có giải trình" → 13,88% (the overdue ratio) | `ratio_metric` is chosen by the first keyword (`qua han`), and the population is always "all" except for one hard-coded overdue hack ([planner_sql_nonheavy.py:1901](../ptsc-chat-data/backend/planner_sql_nonheavy.py:1901)) |
| R1–R3 | ratios shown without n; "13,88%" vs "50,0%" | `_fmt` guesses % from `value ≤ 1`; the ratio SQL returns no numerator; the scalar/ratio sentence comes from the generic insight, not `pmo_narrative` |
| E1–E6 | carry-over questions → 389 / unfiltered lists / `pmo_deadline` abstain ("lâu nhất") | `incurred_period` is free text (`GB-01/2026`, `M`, `PS`, `i) GB-07/2020; ii) PS`); no parser, no tags |
| F3, F5, D1–D7 | deadline questions abstain; "Quý IV/2026" breakdown impossible | `due_date` is free text: 16 shapes, incl. Excel serials (`46296`), `QIII/2026`, `Quý 3/2026`, `7/2026`, invalid `31/6/2026`, multi-part `i) … ii) …` |
| U1–U3 | "đơn vị thành viên" → all 27 departments | no Ban / Đơn vị notion |
| (risk) | a second snapshot would double every count | `subtask_code` PK + drop-and-reload today; no invariant, no history |
| (security) | meeting-report HTML would carry PTSC free text | `export_artifact_html` interpolates without `html.escape` (a v7-wide bug; fix tracked separately on v7). The new renderer must escape everything itself. |

## File map

| File | Change |
|---|---|
| `backend/pmo_normalize.py` | **new** — deadline parts, origin, unit type, `derive(row)` |
| `templates/pmo_task_tracking/schema.sql` | +6 derived columns, +`fact_dtl_obt_task_deadline` |
| `scripts/load_pmo_dataset.py` | runs `schema.sql`, writes derived columns and deadline rows, single-snapshot guard, history table |
| `backend/semantic.py` | `ALLOWED_TABLES` += deadline table; count qualifiers; field labels |
| `backend/planner.py` | `_pmo_p1_parse`, `pmo_ratio_roles`, integration in `_pmo_heuristic_plan`, follow-up carry, LLM catalog scoping |
| `backend/planner_sql_nonheavy.py` | new WHERE clauses, ratio num/pop SQL, `unit_type` dim, detail columns |
| `backend/pmo_narrative.py` | scope for new tags, ratio / anchor / origin / deadline sentences, `_fmt` by column |
| `backend/sql_engine.py` | PMO alias guard in `validate_sql_or_raise` |
| `backend/routers/_query_pipeline.py` | PMO vocab gate on LLM insight; content-summary hook |
| `backend/pmo_content_summary.py` | **new** — flag-off, citation-guarded LLM summary |
| `backend/pmo_meeting_brief.py` | **new** — deterministic per-Ban meeting report → artifact |
| `backend/artifact_store.py` | `ARTIFACT_TYPES` += `pmo_meeting_brief`; escaped renderer dispatch |
| `backend/routers/agents.py` | meeting-brief endpoints; report-review gates |
| `backend/agents/report_review.py` | template gate, wider inputs, evidence verification |
| `backend/config.py` | `PMO_CONTENT_SUMMARY_ENABLED`, `REPORT_REVIEW_ENABLED` (both `False`) |
| `frontend/src/components/PmoMeetingBriefButton.tsx` | **new** |
| `frontend/src/api.ts`, `AppShell.tsx`, `components/ArtifactsPanel.tsx`, `types.ts` | mount + type label |
| `templates/pmo_task_tracking/metrics.yml` | fix `overdue_count` description (`delayed_count` does not exist); new ratio metrics |
| `docs/llm-surface-matrix.md` | 2 rows (content summary; report review update) |
| `tests/backend/test_pmo_p1.py` | **new** — all P1 unit tests |

---

## Task 0 · Branch, golden set, cache, baseline

- [ ] `git checkout feature/pmo-task-tracking && git pull --ff-only` (expect `c3bbf17`).
- [ ] Verify the CTO-edited eval files, then commit them **unchanged**. Expected: `eval_golden_set.jsonl` = `25d21908d76efa3ef50129a03b3331e1`, `pmo_task_tracking_eval.py` = `b6c200c6f9f070349b0d97209a5d6d98`.
  ```bash
  md5 -q templates/pmo_task_tracking/eval_golden_set.jsonl tests/eval/pmo_task_tracking_eval.py
  git add templates/pmo_task_tracking/eval_golden_set.jsonl tests/eval/pmo_task_tracking_eval.py
  git commit -m "test(pmo-p1-0): golden set v2 (70 items) + --strict-all"
  ```
  Changes by the CTO:
  - **+21 P1 items:** N6–N8, E5–E6, Q5–Q6, R1–R4, U1–U3, D1–D7.
  - **F3:** reference now the normalized Q3/2026 set, 58 tasks. The old regex missed `7/2026`, `8/2026`, serial `46235` and `Quý 3/2026`. The P0 check is still `honest_or_subset`, so today's abstain keeps passing.
  - **E1:** must state `08/2026`.
  - **E3:** strict `set` and must state `06/2018`.
  - **Q3:** must state `5,6%` and `3/54`.
  - **Grader:** `--strict-all`, plus `"đảo chiều"` and `"phản ứng sớm"` in the vocab gate.
- [ ] `CACHE_KEY_VERSION = "sql-v109-pmo-p1-normalized"` in `backend/cache.py`. Commit.
- [ ] Baseline: restart the BE, `rm -rf .cache`, then `python tests/eval/pmo_task_tracking_eval.py --json /tmp/pmo-p1-baseline.json`. Expect **P0 37/37, P1 4/33**. Paste the summary into the handback.

## Task 1 · Load-time normalization (D4, D8, D9, D11)

**Files:** create `backend/pmo_normalize.py`; modify `templates/pmo_task_tracking/schema.sql`, `scripts/load_pmo_dataset.py`, `backend/semantic.py` (`ALLOWED_TABLES`); test `tests/backend/test_pmo_p1.py`.

**Interfaces — produces:**
- `deadline_parts(raw) -> list[dict]`
- `origin(raw, snapshot: date) -> tuple[str|None, str|None, int|None]`
- `unit_type(dept) -> str|None`
- `derive(row: dict) -> tuple[dict, list[dict]]` (derived columns, deadline rows)
- Constant `UNIT_CO_QUAN`.

- [ ] **Step 1: failing tests.** Create `tests/backend/test_pmo_p1.py` with the header below. Keep everything P1 in this file.

```python
"""PMO P1 (brief 16) — normalization, planner tags, SQL, narrative.
Synthetic fixture only; the PTSC snapshot is customer data and is not committed."""
from __future__ import annotations

import sqlite3
import sys
from datetime import date
from pathlib import Path
from typing import Any

import pytest

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT / "backend"))

from pmo_normalize import deadline_parts, derive, origin, unit_type  # noqa: E402

SNAPSHOT = "2026-08-21"


@pytest.mark.parametrize(
    ("raw", "expected"),
    [
        ("31/12/2026", [("date", "2026-12-31", 0)]),
        ("Quý III/2026", [("quarter", "2026-09-30", 0)]),
        ("QIV/2026", [("quarter", "2026-12-31", 0)]),
        ("Quý 3/2026", [("quarter", "2026-09-30", 0)]),
        ("46296", [("date", "2026-10-01", 0)]),  # Excel serial
        ("Quá hạn (Q2/2025)", [("quarter", "2025-06-30", 1)]),
        ("Quá hạn\n(Quý II/2026)", [("quarter", "2026-06-30", 1)]),
        ("i) 31/6/2026\nii) iii) QI/2027", [("date", "2026-06-30", 0), ("quarter", "2027-03-31", 0)]),
        ("i) 7/2026\nii) Theo tiến độ khách hàng yêu cầu", [("month", "2026-07-31", 0), ("project", None, 0)]),
        ("i) Quá hạn \n(Quý II/2026)\nii) Đóng", [("quarter", "2026-06-30", 1), ("closed", None, 0)]),
        ("Thường xuyên", [("recurring", None, 0)]),
        (None, [("unknown", None, 0)]),
    ],
)
def test_deadline_parts(raw: str | None, expected: list[tuple]) -> None:
    got = [(p["kind"], p["due_date"], p["is_overdue_part"]) for p in deadline_parts(raw)]
    assert got == expected


def test_origin_codes_follow_khung_bao_cao() -> None:
    snap = date(2026, 8, 21)
    assert origin("M", snap) == ("M", None, 0)
    assert origin("PS", snap) == ("PS", None, None)
    assert origin("GB-06/2018", snap) == ("C", "2018-06", 98)
    assert origin("C-01/2026", snap) == ("C", "2026-01", 7)
    assert origin("i) GB-07/2020; ii) PS", snap) == ("C", "2020-07", 73)
    assert origin("i) ii) PS\r\niii) M", snap) == ("KHAC", None, None)
    assert origin(None, snap) == (None, None, None)


def test_unit_type_mapping() -> None:
    assert unit_type("Ban Công nghiệp") == "Cơ quan Tổng công ty"
    assert unit_type("Phòng Văn phòng") == "Cơ quan Tổng công ty"
    assert unit_type("Công ty mẹ PTSC") == "Cơ quan Tổng công ty"
    assert unit_type("PTSC Marine") == "Đơn vị thành viên"


def test_derive_row() -> None:
    full, parts = derive({
        "subtask_code": "2026-001-01", "task_code": "2026-001", "updated_at": SNAPSHOT,
        "due_date": "i) 31/12/2026\nii) Quá hạn (31/5/2026)\niii) Quá hạn (30/6/2026)",
        "incurred_period": "GB-03/2025", "lead_department": "PTSC Marine",
    })
    assert full["overdue_since"] == "2026-05-31"
    assert full["days_overdue"] == 82
    assert (full["origin_kind"], full["origin_period"], full["origin_age_months"]) == ("C", "2025-03", 17)
    assert full["unit_type"] == "Đơn vị thành viên"
    assert [(p["part_no"], p["due_date"], p["days_to_due"]) for p in parts] == [
        (1, "2026-05-31", -82), (2, "2026-06-30", -52), (3, "2026-12-31", 132)]


def test_derive_requires_snapshot() -> None:
    with pytest.raises(ValueError):
        derive({"subtask_code": "x", "task_code": "x", "updated_at": None})
```

- [ ] **Step 2:** `pytest tests/backend/test_pmo_p1.py -q` → fails (`ModuleNotFoundError: pmo_normalize`).

- [ ] **Step 3: implement `backend/pmo_normalize.py`.** The CTO ran this exact code over all 461 rows: 0 unparsed text parts, and the parsed overdue parts agree with `is_overdue` on every row.

```python
"""pmo_task_tracking load-time normalization (brief 16, decision D4).

The PTSC report keeps deadlines, meeting origin and owning unit as free text.
Parse them ONCE when a snapshot is loaded, into derived columns on
fact_dtl_obt_task plus one row per deadline part in fact_dtl_obt_task_deadline,
so query SQL never parses text. Raw columns are left untouched.
"""
from __future__ import annotations

import calendar
import re
from datetime import date, timedelta
from typing import Any

_ROMAN_Q = {"I": 1, "II": 2, "III": 3, "IV": 4, "1": 1, "2": 2, "3": 3, "4": 4}
_OVERDUE = re.compile(r"Quá\s*hạn\s*\(([^)]*)\)", re.IGNORECASE)
_DATE = re.compile(r"(?<![\d/])(\d{1,2})/(\d{1,2})/(\d{4})(?![\d/])")
_QUARTER = re.compile(r"(?:Quý|Q)\s*(IV|III|II|I|[1-4])\s*/\s*(\d{4})", re.IGNORECASE)
_MONTH = re.compile(r"(?<![\d/])(\d{1,2})/(\d{4})(?![\d/])")
_SERIAL = re.compile(r"(?<![\d/])(4\d{4})(?![\d/])")  # Excel day serials 40000–49999 (2009–2036)
_RECURRING = re.compile(r"thường\s*xuyên|hằng\s*(?:tháng|quý|tuần|năm)|liên\s*tục", re.IGNORECASE)
_CLOSED = re.compile(r"\bđóng\b", re.IGNORECASE)
_PROJECT = re.compile(r"theo\s*tiến\s*độ", re.IGNORECASE)
_ORIGIN_DATED = re.compile(r"(?:GB|C)\s*-\s*(\d{1,2})/(\d{4})", re.IGNORECASE)

# D5 — pending owner confirmation for the two non-"Ban" members of the set.
UNIT_CO_QUAN = frozenset({"Phòng Văn phòng", "Công ty mẹ PTSC"})
UNIT_TYPE_HQ = "Cơ quan Tổng công ty"
UNIT_TYPE_MEMBER = "Đơn vị thành viên"


def _month_end(year: int, month: int) -> date:
    return date(year, month, calendar.monthrange(year, month)[1])


def _quarter_of(d: date) -> str:
    return f"{d.year}-Q{(d.month - 1) // 3 + 1}"


def _parse_dated(text: str) -> list[tuple[str, date]]:
    """(kind, deadline) for every dated token. Full dates are consumed before
    months so "30/6/2026" never also yields month "6/2026"."""
    out: list[tuple[str, date]] = []
    for m in _DATE.finditer(text):
        day, month, year = int(m.group(1)), int(m.group(2)), int(m.group(3))
        if 1 <= month <= 12:
            # "31/6/2026" exists in the source; clamp to the month's last day.
            out.append(("date", date(year, month, min(day, calendar.monthrange(year, month)[1]))))
    rest = _DATE.sub(" ", text)
    for m in _QUARTER.finditer(rest):
        quarter, year = _ROMAN_Q[m.group(1).upper()], int(m.group(2))
        out.append(("quarter", _month_end(year, quarter * 3)))
    rest = _QUARTER.sub(" ", rest)
    for m in _MONTH.finditer(rest):
        month, year = int(m.group(1)), int(m.group(2))
        if 1 <= month <= 12:
            out.append(("month", _month_end(year, month)))
    rest = _MONTH.sub(" ", rest)
    for m in _SERIAL.finditer(rest):
        out.append(("date", date(1899, 12, 30) + timedelta(days=int(m.group(1)))))
    return out


def _part(kind: str, due: date | None, overdue: int) -> dict[str, Any]:
    return {
        "kind": kind,
        "due_date": due.isoformat() if due else None,
        "due_quarter": _quarter_of(due) if due else None,
        "is_overdue_part": overdue,
    }


def deadline_parts(raw: str | None) -> list[dict[str, Any]]:
    """One dict per deadline part of a due_date cell (D8: a row may have several)."""
    if raw is None or not str(raw).strip():
        return [_part("unknown", None, 0)]
    text = str(raw)
    parts: list[dict[str, Any]] = []
    for m in _OVERDUE.finditer(text):
        dated = _parse_dated(m.group(1))
        parts += [_part(kind, due, 1) for kind, due in dated] or [_part("unknown", None, 1)]
    rest = _OVERDUE.sub(" ", text)
    parts += [_part(kind, due, 0) for kind, due in _parse_dated(rest)]
    for rx, kind in ((_RECURRING, "recurring"), (_CLOSED, "closed"), (_PROJECT, "project")):
        parts += [_part(kind, None, 0) for _ in rx.finditer(rest)]
    if re.search(r"Quá\s*hạn", rest, re.IGNORECASE) and not any(p["is_overdue_part"] for p in parts):
        parts.append(_part("unknown", None, 1))
    return parts or [_part("unknown", None, 0)]


def origin(raw: str | None, snapshot: date) -> tuple[str | None, str | None, int | None]:
    """(origin_kind, origin_period 'YYYY-MM', origin_age_months) per the Khung báo cáo
    giao ban codes: M = new at this meeting, PS = raised at the previous meeting,
    C-mm/yyyy (GB-mm/yyyy in the data) = carried over from that meeting (D7)."""
    if raw is None or not str(raw).strip():
        return None, None, None
    text = str(raw).strip()
    if text.upper() == "M":
        return "M", None, 0
    if text.upper() == "PS":
        return "PS", None, None
    periods = [(int(y), int(m)) for m, y in _ORIGIN_DATED.findall(text) if 1 <= int(m) <= 12]
    if periods:
        year, month = min(periods)
        return "C", f"{year:04d}-{month:02d}", (snapshot.year - year) * 12 + (snapshot.month - month)
    return "KHAC", None, None


def unit_type(dept: str | None) -> str | None:
    if not dept:
        return None
    return UNIT_TYPE_HQ if dept.startswith("Ban ") or dept in UNIT_CO_QUAN else UNIT_TYPE_MEMBER


def derive(row: dict[str, Any]) -> tuple[dict[str, Any], list[dict[str, Any]]]:
    """Derived columns for one fact_dtl_obt_task row + its deadline rows."""
    try:
        snap = date.fromisoformat(str(row.get("updated_at") or "")[:10])
    except ValueError as exc:
        raise ValueError(f"row {row.get('subtask_code')!r} has no valid updated_at snapshot date") from exc
    deadline_rows: list[dict[str, Any]] = []
    overdue_dates: list[str] = []
    for part_no, part in enumerate(deadline_parts(row.get("due_date")), start=1):
        due = part["due_date"]
        deadline_rows.append({
            "subtask_code": row["subtask_code"],
            "task_code": row["task_code"],
            "part_no": part_no,
            "due_kind": part["kind"],
            "due_date": due,
            "due_quarter": part["due_quarter"],
            "is_overdue_part": part["is_overdue_part"],
            "days_to_due": (date.fromisoformat(due) - snap).days if due else None,
        })
        if part["is_overdue_part"] and due:
            overdue_dates.append(due)
    deadline_rows.sort(key=lambda r: (r["due_date"] is None, r["due_date"] or "", r["part_no"]))
    for i, r in enumerate(deadline_rows, start=1):
        r["part_no"] = i
    overdue_since = min(overdue_dates) if overdue_dates else None
    kind, period, age = origin(row.get("incurred_period"), snap)
    derived = {
        **row,
        "overdue_since": overdue_since,
        "days_overdue": (snap - date.fromisoformat(overdue_since)).days if overdue_since else None,
        "origin_kind": kind,
        "origin_period": period,
        "origin_age_months": age,
        "unit_type": unit_type(row.get("lead_department")),
    }
    return derived, deadline_rows
```

- [ ] **Step 4: schema.** In `templates/pmo_task_tracking/schema.sql`, insert after `is_overdue`:

```sql
    -- derived at load time by backend/pmo_normalize.py (brief 16, D4) — raw text columns stay untouched
    overdue_since           TEXT,                      -- earliest deadline written inside "Quá hạn (…)", ISO date
    days_overdue            INTEGER,                   -- snapshot date (updated_at) − overdue_since, days
    origin_kind             TEXT,                      -- 'M' | 'PS' | 'C' | 'KHAC' (Khung báo cáo giao ban codes)
    origin_period           TEXT,                      -- 'YYYY-MM' of the earliest GB-/C- meeting, when dated
    origin_age_months       INTEGER,                   -- months from origin_period to the snapshot month
    unit_type               TEXT,                      -- 'Cơ quan Tổng công ty' | 'Đơn vị thành viên' (D5)
```

  Then, after the indexes:

```sql
-- One row per deadline part of fact_dtl_obt_task.due_date (a cell may hold several:
-- "i) 31/12/2026 ii) Quá hạn (31/5/2026)"). Written by the loader; current snapshot only.
CREATE TABLE IF NOT EXISTS fact_dtl_obt_task_deadline (
    subtask_code     TEXT NOT NULL,
    task_code        TEXT NOT NULL,
    part_no          INTEGER NOT NULL,
    due_kind         TEXT NOT NULL,             -- date | month | quarter | recurring | closed | project | unknown
    due_date         TEXT,                      -- ISO; month / quarter → last day of the period
    due_quarter      TEXT,                      -- 'YYYY-Qn'
    is_overdue_part  INTEGER NOT NULL DEFAULT 0, -- part written inside "Quá hạn (…)"
    days_to_due      INTEGER,                   -- due_date − snapshot date; negative = already past
    PRIMARY KEY (subtask_code, part_no)
);

CREATE INDEX IF NOT EXISTS idx_obt_deadline_subtask ON fact_dtl_obt_task_deadline (subtask_code);
CREATE INDEX IF NOT EXISTS idx_obt_deadline_quarter ON fact_dtl_obt_task_deadline (due_quarter);
CREATE INDEX IF NOT EXISTS idx_obt_origin_period   ON fact_dtl_obt_task (origin_period);
```

  Add `"fact_dtl_obt_task_deadline"` to `ALLOWED_TABLES` in `semantic.py`, under `# pmo_task_tracking tables`. Run `python scripts/check_schema_sync.py --all`: expect OK, 41 tables across 5 templates.

- [ ] **Step 5: loader.** Rewrite `scripts/load_pmo_dataset.py` `main()`:
  - Drop its private DDL. Run `SET search_path TO public`, then `DROP TABLE IF EXISTS fact_dtl_obt_task_deadline, fact_dtl_obt_task`, then execute `templates/pmo_task_tracking/schema.sql`. This keeps one source of truth, and the columns can't drift.
  - **Single-snapshot guard (D11):** `snapshots = {r.get("updated_at") for r in records}`. If `len(snapshots) != 1`, exit 2 with `"file chứa {n} kỳ cập nhật {sorted(snapshots)} — nạp từng kỳ một"`.
  - For each record: `full, parts = derive({c: _norm(r.get(c)) for c in SOURCE_COLUMNS})`. Keep the existing `is_overdue` derivation. INSERT `full` with all columns including derived. `executemany` the parts into `fact_dtl_obt_task_deadline`.
  - History:
    ```sql
    CREATE TABLE IF NOT EXISTS public.pmo_task_snapshot_history (LIKE public.fact_dtl_obt_task);
    ALTER TABLE public.pmo_task_snapshot_history DROP CONSTRAINT IF EXISTS pmo_task_snapshot_history_pkey;
    DELETE FROM public.pmo_task_snapshot_history WHERE updated_at = %s;
    INSERT INTO public.pmo_task_snapshot_history SELECT * FROM public.fact_dtl_obt_task;
    ```
    Add a docstring line: *"loader-owned; NOT in ALLOWED_TABLES until the trend feature (post-pilot)"*.
  - Print a summary with these counts: rows, tasks, deadline parts, rows without a dated part, `origin_kind` counts. On the current export expect **461 / 389 / 536 parts / 197 / M 40 · PS 39 · C 381 · KHAC 1** (row grain).

- [ ] **Step 6: test fixture helper** (in `test_pmo_p1.py`). Every later task uses it:

```python
def load_fixture(rows: list[dict[str, Any]]) -> sqlite3.Connection:
    db = sqlite3.connect(":memory:")
    db.executescript((ROOT / "templates" / "pmo_task_tracking" / "schema.sql").read_text(encoding="utf-8"))
    for row in rows:
        full, parts = derive({"updated_at": SNAPSHOT, **row})
        db.execute(f"INSERT INTO fact_dtl_obt_task ({', '.join(full)}) VALUES ({', '.join('?' * len(full))})",
                   list(full.values()))
        for part in parts:
            db.execute(f"INSERT INTO fact_dtl_obt_task_deadline ({', '.join(part)}) VALUES ({', '.join('?' * len(part))})",
                       list(part.values()))
    return db
```

- [ ] **Step 7:** tests pass. The existing `test_pmo_task_tracking.py` must stay green: derived columns are nullable, so its fixture still loads. Commit `feat(pmo-p1-1): load-time normalization of deadlines, origin, unit type`.

## Task 2 · Close the heavy-first leak on PMO's LLM fallthrough (N6, N8)

This is the most serious P1 finding. The LLM path answered a PMO task question with heavy-industry columns and "billing". The deterministic lookup in Task 3 fixes these two items. This task fixes **the class**: any PMO question that falls through must stay in PMO vocabulary.

**Files:** `backend/planner.py`, `backend/sql_engine.py`, `backend/routers/_query_pipeline.py`; test `test_pmo_p1.py`.

- [ ] **Step 1: failing tests.**

```python
from request_context import RequestContext, request_context_scope  # noqa: E402


def test_pmo_llm_planner_catalog_is_pmo_only() -> None:
    from planner import _pmo_llm_catalog
    dims, kpis = _pmo_llm_catalog()
    assert set(dims) == {"lead_department", "task_group_name", "task_type_name", "unit_type"}
    assert "total_tasks" in kpis and "overdue_ratio" in kpis
    assert not {"revenue", "contract_progress", "work_package_id", "project_risk_score"} & (set(dims) | set(kpis))


def test_pmo_llm_plan_is_restricted_to_pmo_fields() -> None:
    from planner import _pmo_restrict_plan
    from schemas import QueryPlan
    leaked = QueryPlan(intent="project", query_mode="generic", strategy="llm", complexity="low",
                       detail_level="summary", dimensions=["work_package_id"], kpis=["contract_progress", "revenue"],
                       ranking_metric="contract_progress", requested_fields=["work_package_name", "task_status"],
                       coverage_profile=["contract_progress"], time_grain="none", limit=20, rationale="x")
    with request_context_scope(RequestContext(org_id="pmo_task_tracking")):
        clean = _pmo_restrict_plan(leaked)
    assert clean.intent == "generic"
    assert clean.dimensions == [] and clean.kpis == ["total_tasks"] and clean.ranking_metric == "total_tasks"
    assert clean.requested_fields == ["task_status"] and clean.coverage_profile == []


def test_pmo_sql_with_heavy_alias_is_rejected() -> None:
    from sql_engine import validate_sql_or_raise
    sql = "SELECT t.task_code AS work_package_name, t.task_force_status AS contract_progress FROM fact_dtl_obt_task t"
    with request_context_scope(RequestContext(org_id="pmo_task_tracking")):
        with pytest.raises(ValueError, match="pmo_heavy_alias"):
            validate_sql_or_raise(sql, strategy="llm")
    with request_context_scope(RequestContext(org_id="heavy_industry")):
        pass  # heavy tenants never run this check (see the implementation gate)
```

- [ ] **Step 2: implement.** In `planner.py`:

```python
_PMO_LLM_DIMENSIONS = ("lead_department", "task_group_name", "task_type_name", "unit_type")


def _pmo_llm_catalog() -> tuple[list[str], list[str]]:
    """The only dimensions / KPIs the LLM planner may use for a PMO question. The
    shared VALID_DIMENSIONS / get_allowed_metrics() are unions across templates incl.
    heavy_industry — offering them made the LLM plan work_package_id/contract_progress
    for a PMO task question (brief 16, N6/N8)."""
    from metric_registry import load_template_metric_records
    kpis = sorted({str(r.get("name")) for r in load_template_metric_records("pmo_task_tracking") if r.get("name")})
    return list(_PMO_LLM_DIMENSIONS), kpis


def _pmo_restrict_plan(plan: QueryPlan) -> QueryPlan:
    from semantic import _parse_schema_columns, load_template_schema_ddl
    dims, kpis = _pmo_llm_catalog()
    columns = set().union(*_parse_schema_columns(load_template_schema_ddl("pmo_task_tracking")).values())
    allowed_fields = columns | set(kpis)
    keep_kpis = [k for k in plan.kpis if k in kpis] or ["total_tasks"]
    return plan.model_copy(update={
        "intent": "generic",
        "dimensions": [d for d in plan.dimensions if d in dims],
        "kpis": keep_kpis,
        "ranking_metric": plan.ranking_metric if plan.ranking_metric in kpis else keep_kpis[0],
        "requested_fields": [f for f in plan.requested_fields if f in allowed_fields],
        "coverage_profile": [f for f in plan.coverage_profile if f in allowed_fields],
    })
```

  In `build_query_plan`, replace the two payload lines:

```python
    is_pmo = get_current_org_template() == "pmo_task_tracking"
    allowed_dimensions, allowed_kpis = (
        _pmo_llm_catalog() if is_pmo else (sorted(VALID_DIMENSIONS), sorted(get_allowed_metrics()))
    )
    payload = {
        ...
        "allowed_dimensions": allowed_dimensions,
        "allowed_kpis": allowed_kpis,
        ...
    }
```

  After `sanitized = _sanitize_plan(merged)`, add `if is_pmo: sanitized = _pmo_restrict_plan(sanitized)`.

  **Check** that `_sanitize_plan` does not re-add heavy KPIs after the restriction. If it does, restrict after it, which is where the line above already sits.

- [ ] **Step 3: alias guard** in `sql_engine.validate_sql_or_raise`, after the existing validations, before the return. The raise feeds the existing correction / regeneration loop:

```python
    if get_current_org_template() == "pmo_task_tracking":
        leaked = _pmo_heavy_aliases(cleaned)
        if leaked:
            raise ValueError(f"pmo_heavy_alias: {', '.join(leaked)} — dùng tên cột của fact_dtl_obt_task")
```

```python
@functools.lru_cache(maxsize=1)
def _pmo_heavy_alias_denylist() -> frozenset[str]:
    from metadata_registry import REGISTRY
    from planner_intent import KPI_KEYWORDS
    from semantic import _parse_schema_columns, load_template_schema_ddl
    pmo_cols = set().union(*_parse_schema_columns(load_template_schema_ddl("pmo_task_tracking")).values())
    heavy = set(REGISTRY.dimension_to_entity_type) | set(KPI_KEYWORDS)
    return frozenset(heavy - pmo_cols - {"total_tasks", "overdue_ratio", "focus_task_ratio", "reported_task_ratio"})


def _pmo_heavy_aliases(sql: str) -> list[str]:
    aliases = {a.lower() for a in re.findall(r"\bAS\s+([a-zA-Z_][a-zA-Z0-9_]*)", sql, flags=re.IGNORECASE)}
    return sorted(aliases & _pmo_heavy_alias_denylist())
```

  (`REGISTRY` is `metadata_registry.REGISTRY`, the same object `planner.py` imports. CTO-checked: the denylist contains `work_package_name`, `work_package_id`, `contract_progress`, `project_risk_score`, `project_progress`, `unit_name` and `revenue`, and none of the PMO columns or deterministic aliases.) Add a test that the deterministic PMO SQL of every golden P0 plan passes the guard. Build them with `heuristic_plan` + `build_nonheavy_deterministic_sql` under the PMO context, as `test_pmo_task_tracking.py` does.

- [ ] **Step 4: insight vocab gate.** In `_query_pipeline._pmo_finalize`: when the template is PMO and the plan carries **no** `pmo_shape=` (the LLM path), check the candidate's `summary` + `trends` + `causes` against `("billing", "gói công việc", "doanh thu", "hợp đồng", "dự án", "oee")`, lower-cased. On a hit, return `build_deterministic_insight_payload(question, rows, columns, tables_used)` with `causes=[]` and `actions=[]`. Log `pmo_insight_vocab_rejected` with the org id only. `"hợp đồng"` / `"dự án"` can occur inside PTSC task names. That's acceptable, because the fallback is still a correct answer.
- [ ] **Step 5:** tests pass. Add to `test_pmo_shared_changes.py`: under `mechanical_manufacturing`, `build_query_plan`'s payload still uses `sorted(VALID_DIMENSIONS)`. Assert through `_pmo_llm_catalog` not being called: patch it to raise, run a mechanical `heuristic_plan`-only question. Commit `fix(pmo-p1-2): scope the LLM planner and SQL aliases to the PMO catalog`.

## Task 3 · P1 tag parser + task-code lookup (N5–N8)

**Files:** `backend/planner.py`, `backend/planner_sql_nonheavy.py`, `backend/pmo_narrative.py`.

- [ ] **Step 1: failing tests** (append to `test_pmo_p1.py`):

```python
from planner import _pmo_p1_parse, heuristic_plan  # noqa: E402
from planner_sql_nonheavy import build_nonheavy_deterministic_sql  # noqa: E402
from planner_text import normalize_text  # noqa: E402

PMO = "pmo_task_tracking"


def _plan_sql(question: str) -> tuple[Any, str]:
    with request_context_scope(RequestContext(org_id=PMO)):
        plan = heuristic_plan(question)
        return plan, build_nonheavy_deterministic_sql(plan, None) or ""


def _nt(q: str) -> str:
    import re
    return re.sub(r"\bgiao ban\b", "giaoban", normalize_text(q))


@pytest.mark.parametrize(("question", "tags"), [
    ("Kết quả thực hiện của nhiệm vụ 2026-065 đến nay thế nào?", ["pmo_code=2026-065"]),
    ("Hạng mục 2026-010-01 đang ở trạng thái nào?", ["pmo_subcode=2026-010-01"]),
    ("Nhiệm vụ nào đã qua mốc hạn nhưng báo cáo chưa ghi quá hạn?", ["pmo_due_unmarked=1"]),
    ("Có bao nhiêu nhiệm vụ đã quá hạn trên 6 tháng?", ["pmo_overdue=1", "pmo_overdue_days=180"]),
    ("Những nhiệm vụ nào sắp đến hạn trong 30 ngày tới?", ["pmo_due_within=30"]),
    ("Mỗi ban có bao nhiêu nhiệm vụ đến hạn trong Quý IV/2026?", ["pmo_due_q=2026-Q4"]),
    ("Có bao nhiêu hạng mục không có mốc hạn cụ thể?", ["pmo_due_none=1"]),
    ("Có bao nhiêu nhiệm vụ mới được giao tại cuộc họp giao ban kỳ này?", ["pmo_origin=M"]),
    ("Có bao nhiêu nhiệm vụ phát sinh từ cuộc họp giao ban liền trước?", ["pmo_origin=PS"]),
    ("Nhiệm vụ nào tồn đọng qua nhiều kỳ giao ban nhất?", ["pmo_origin=oldest"]),
    ("Những nhiệm vụ nào tồn đọng từ các kỳ giao ban năm 2025 trở về trước?", ["pmo_origin_to=2025-12"]),
    ("Ban nào có nhiều nhiệm vụ quá hạn nhưng chưa giải trình lý do nhất?", ["pmo_reason=missing", "pmo_overdue=1"]),
    ("Có bao nhiêu nhiệm vụ chưa được cập nhật trạng thái?", ["pmo_status=no_status"]),
    ("Các đơn vị thành viên có bao nhiêu nhiệm vụ quá hạn?", ["pmo_org=member"]),
])
def test_p1_parse_tags(question: str, tags: list[str]) -> None:
    assert _pmo_p1_parse(_nt(question)).tags == tags


def test_p1_parse_consumes_so_p0_detectors_do_not_cross_fire() -> None:
    p = _pmo_p1_parse(_nt("Nhiệm vụ nào đã qua mốc hạn nhưng báo cáo chưa ghi quá hạn?"))
    assert "qua han" not in p.ntext  # else P0 adds pmo_overdue=1
    p = _pmo_p1_parse(_nt("Ban nào có nhiều nhiệm vụ quá hạn nhưng chưa giải trình lý do nhất?"))
    assert "ly do" not in p.ntext  # else P0 turns it into a content=reason detail list
    assert "ban nao" in p.ntext  # the dimension cue must survive


def test_p1_parse_leaves_every_p0_golden_question_alone() -> None:
    import json
    golden = ROOT / "templates" / PMO / "eval_golden_set.jsonl"
    for line in golden.read_text(encoding="utf-8").splitlines():
        item = json.loads(line)
        if item["priority"] == "P0" and item["id"] not in ("PMO-F3", "PMO-F5"):
            p = _pmo_p1_parse(_nt(item["q"]))
            assert not p.tags and not p.dim, item["id"]


def test_task_code_lookup_filters_and_shows_all_content() -> None:
    plan, sql = _plan_sql("Tình hình thực hiện nhiệm vụ 2026-245 hiện nay ra sao?")
    assert "pmo_shape=detail" in plan.rationale
    assert "t.task_code = '2026-245'" in sql
    for col in ("t.task_result", "t.execution_summary", "t.next_plan", "t.overdue_reason",
                "t.task_force_comments", "t.proposed_recommendation"):
        assert col in sql
    _, sql = _plan_sql("Hạng mục 2026-010-01 đang ở trạng thái nào?")
    assert "t.subtask_code = '2026-010-01'" in sql
```

- [ ] **Step 2: implement `_pmo_p1_parse`** in `planner.py`, next to `_pmo_abstain_reason`. Use the CTO-verified code below. It was run over all 70 golden questions: no P0 item is touched except F3/F5 (intended), and every P1 item gets the expected tags.

```python
_PMO_ROMAN = {"i": 1, "ii": 2, "iii": 3, "iv": 4, "1": 1, "2": 2, "3": 3, "4": 4}
_PMO_TASK_CODE = re.compile(r"(?<![\d-])(20\d{2}-\d{3})(-\d{2})?(?![\d-])")


@dataclass
class _PmoP1Parse:
    ntext: str
    tags: list[str] = field(default_factory=list)
    dim: str = ""
    lookup: bool = False


def _pmo_consume(p: _PmoP1Parse, pattern: str) -> re.Match[str] | None:
    m = re.search(pattern, p.ntext)
    if m:
        p.ntext = p.ntext[: m.start()] + " _ " + p.ntext[m.end():]
    return m


def _pmo_p1_parse(ntext: str) -> _PmoP1Parse:
    """P1 filters (brief 16) parsed BEFORE the P0 detectors. Each matched span is
    removed from ntext so "chưa ghi quá hạn" never becomes pmo_overdue=1 and
    "giải trình lý do" never becomes a content ask. ntext must already have
    "giao ban" collapsed to "giaoban"."""
    p = _PmoP1Parse(ntext=ntext)

    m = _PMO_TASK_CODE.search(p.ntext)
    if m:
        p.tags.append(f"pmo_subcode={m.group(1)}{m.group(2)}" if m.group(2) else f"pmo_code={m.group(1)}")
        p.lookup = True
        p.ntext = p.ntext[: m.start()] + " _ " + p.ntext[m.end():]

    # deadlines (D8/D9) — before the overdue / explanation detectors
    if _pmo_consume(p, r"(?:da )?qua (?:moc )?han nhung (?:bao cao )?chua (?:ghi|danh dau|bao) (?:la )?qua han"):
        p.tags.append("pmo_due_unmarked=1")
    m = _pmo_consume(p, r"qua han (?:tren|hon|qua|tu|it nhat) (\d+) (thang|ngay)")
    if m:
        p.tags += ["pmo_overdue=1", f"pmo_overdue_days={int(m.group(1)) * (30 if m.group(2) == 'thang' else 1)}"]
    if _pmo_consume(p, r"qua han lau nhat|qua han (?:cu|som) nhat|tre han lau nhat"):
        p.tags += ["pmo_overdue=1", "pmo_overdue_oldest=1"]
    if _pmo_consume(p, r"qua han bao lau"):
        p.tags += ["pmo_overdue=1", "pmo_sort=days_overdue"]
    m = _pmo_consume(p, r"sap (?:den|het) han(?: trong (\d+) ngay(?: toi| sap toi)?)?"
                        r"|(?:den|het) han trong (\d+) ngay (?:toi|sap toi)")
    if m:
        p.tags.append(f"pmo_due_within={int(m.group(1) or m.group(2) or 30)}")
    m = _pmo_consume(p, r"(?:den han|het han|co han|han)(?: trong| vao)? (?:quy|q) ?(iv|iii|ii|i|[1-4]) ?/ ?(\d{4})")
    if m:
        p.tags.append(f"pmo_due_q={m.group(2)}-Q{_PMO_ROMAN[m.group(1)]}")
    m = _pmo_consume(p, r"(?:den han|het han|co han|han)(?: trong| vao)? thang (\d{1,2}) ?/ ?(\d{4})")
    if m:
        p.tags.append(f"pmo_due_m={m.group(2)}-{int(m.group(1)):02d}")
    if _pmo_consume(p, r"khong co (?:moc )?(?:thoi )?han(?: cu the)?|khong co deadline|chua co (?:moc )?han(?: cu the)?"):
        p.tags.append("pmo_due_none=1")

    # carry-over — Khung báo cáo giao ban codes M / PS / C-mm/yyyy (D7)
    if _pmo_consume(p, r"moi (?:duoc )?(?:giao|neu|phat sinh)(?: ra)?(?: tai| trong)? (?:cuoc hop|ky hop|giaoban)"
                       r"(?: giaoban)?(?: ky nay| lan nay| nay)?"):
        p.tags.append("pmo_origin=M")
    if _pmo_consume(p, r"phat sinh (?:them )?tu (?:cuoc hop|ky hop|giaoban)(?: giaoban)? (?:lien )?truoc"):
        p.tags.append("pmo_origin=PS")
    if _pmo_consume(p, r"ton dong (?:qua nhieu ky(?: giaoban)?|lau) nhat|ton (?:lau|nhieu ky) nhat|treo lau nhat"):
        p.tags.append("pmo_origin=oldest")
    m = _pmo_consume(p, r"ton dong tu (?:cac )?(?:ky )?(?:giaoban )?(?:nam )?(\d{4}) (?:tro ve truoc|tro ve)"
                        r"|ton dong (?:tu )?truoc nam (\d{4})")
    if m:
        p.tags.append(f"pmo_origin_to={int(m.group(1)) if m.group(1) else int(m.group(2)) - 1}-12")
    m = _pmo_consume(p, r"(?:tu|co tu) (?:ky |cuoc hop )?(?:giaoban )?thang (\d{1,2}) ?/ ?(\d{4})")
    if m:
        p.tags.append(f"pmo_origin_at={m.group(2)}-{int(m.group(1)):02d}")

    # overdue explanation (mandatory per the Khung) and missing status
    if _pmo_consume(p, r"chua (?:co )?giai trinh(?: ly do)?|chua co ly do|khong (?:co )?(?:giai trinh|ly do)"):
        p.tags += ["pmo_reason=missing", "pmo_overdue=1"]  # only overdue items owe an explanation
    elif _pmo_consume(p, r"(?:da )?(?:co )?giai trinh(?: ly do)?|da co ly do"):
        p.tags.append("pmo_reason=present")
    if _pmo_consume(p, r"chua (?:duoc )?cap nhat trang thai|chua co trang thai|khong co trang thai"):
        p.tags.append("pmo_status=no_status")

    # Cơ quan Tổng công ty vs đơn vị thành viên (D5)
    hq = _pmo_consume(p, r"(?:khoi )?co quan (?:tong cong ty|tct)|khoi co quan|cac ban (?:chuyen mon|tham muu|co quan)")
    member = _pmo_consume(p, r"don vi thanh vien(\s+nao)?|khoi don vi")
    if (hq and member) or _pmo_consume(p, r"theo khoi|tung khoi|moi khoi"):
        p.dim = "unit_type"
    elif hq:
        p.tags.append("pmo_org=hq")
    elif member:
        p.tags.append("pmo_org=member")
        if member.group(1):
            p.dim = "lead_department"

    seen: set[str] = set()
    p.tags = [t for t in p.tags if not (t in seen or seen.add(t))]
    return p
```

  (`from dataclasses import dataclass, field` at the top of `planner.py` if missing.)

- [ ] **Step 3: integrate** into `_pmo_heuristic_plan`:

```python
    ntext = re.sub(r"\bgiao ban\b", "giaoban", ntext)
    ratio_text = ntext  # D10 reads the unconsumed wording (Task 5)
    p1 = _pmo_p1_parse(ntext)
    ntext = p1.ntext
    abstain_reason = _pmo_abstain_reason(ntext)
```

  - After the existing dim detection: `if p1.dim: dim = p1.dim`.
  - Replace `tags: list[str] = []` with `tags: list[str] = list(p1.tags)`.
  - In the content block, before `if content: tags.append(...)`: `if p1.lookup and not content: content = ["result", "plan", "reason", "comments", "recommendation"]`.
  - First branch of the shape chain: `if p1.lookup and not (is_count or is_ratio): shape = "detail"`, then the existing `elif is_list or …`.
  - At the end, dedupe `tags` preserving order. The P0 `qua han` detector can re-add `pmo_overdue=1`.

- [ ] **Step 4: builder.** In `_pmo_where` add:

```python
    if tags.get("pmo_code"):
        clauses.append(f"t.task_code = '{sql_safe(tags['pmo_code'])}'")
    if tags.get("pmo_subcode"):
        clauses.append(f"t.subtask_code = '{sql_safe(tags['pmo_subcode'])}'")
```

- [ ] **Step 5: narrative.** In `pmo_postprocess_insight`, `detail` branch, when `pmo_code`/`pmo_subcode` is set:
  - No rows → `"Không tìm thấy nhiệm vụ mã {code} trong dữ liệu hiện có."` Never broaden.
  - Rows present → `"Nhiệm vụ {code} ({lead_department}) có {n} hạng mục."`, followed by the latest `task_result` of the first row, quoted and clipped to 200 chars, or `"chưa báo cáo kết quả"`.
  - `scope_sentence`: `"nhiệm vụ {code}"` / `"hạng mục {subcode}"`.
- [ ] **Step 6:** tests pass. Commit `feat(pmo-p1-3): P1 tag parser + task-code lookup`.

## Task 4 · Explanation and status filters (Q1, Q2, Q4, Q5, Q6)

- [ ] **Step 1: failing tests.**

```python
def test_overdue_without_explanation_is_a_filter_not_a_content_ask() -> None:
    plan, sql = _plan_sql("Ban nào có nhiều nhiệm vụ quá hạn nhưng chưa giải trình lý do nhất?")
    assert "pmo_shape=count_by_dim" in plan.rationale
    assert "t.is_overdue = 1" in sql
    assert "NULLIF(TRIM(t.overdue_reason), '') IS NULL" in sql
    assert "AS so_nhiem_vu_qua_han_chua_giai_trinh_count" in sql


def test_no_status_filter() -> None:
    _, sql = _plan_sql("Có bao nhiêu nhiệm vụ chưa được cập nhật trạng thái?")
    assert "t.task_status IS NULL" in sql
    assert "COUNT(DISTINCT t.task_code) AS so_nhiem_vu_chua_cap_nhat_count" in sql


def test_explanation_label_round_trips() -> None:
    from semantic import field_labels
    with request_context_scope(RequestContext(org_id=PMO)):
        label = field_labels(["so_nhiem_vu_qua_han_chua_giai_trinh_count"])["so_nhiem_vu_qua_han_chua_giai_trinh_count"]
    assert label.lower() == "số nhiệm vụ quá hạn chưa giải trình lý do"
```

- [ ] **Step 2: implement.**
  - `_PMO_STATUS_SQL["no_status"] = "t.task_status IS NULL"`.
  - `_PMO_STATUS_ALIAS["no_status"] = "chua_cap_nhat"`.
  - `_PMO_STATUS_LABELS` in `pmo_narrative` gets `"no_status": "chưa cập nhật trạng thái"`.
  - In `_pmo_where`, inside the `include_type_status` block (renamed in Task 5):

```python
        if tags.get("pmo_reason") == "missing":
            clauses.append("NULLIF(TRIM(t.overdue_reason), '') IS NULL")
        elif tags.get("pmo_reason") == "present":
            clauses.append("NULLIF(TRIM(t.overdue_reason), '') IS NOT NULL")
```

  - `_pmo_count_alias`: append the reason qualifier after `qua_han`, i.e. `"chua_giai_trinh"` / `"da_giai_trinh"`.
  - `semantic._PMO_COUNT_QUALIFIER_LABELS`: append `"chua_giai_trinh": "chưa giải trình lý do"` and `"da_giai_trinh": "đã giải trình lý do"`, **after** `qua_han`, because the order is the parse order.
  - `scope_sentence`: `"chưa giải trình lý do"` / `"đã có giải trình lý do"`.
- [ ] **Step 3:** tests pass. Commit `feat(pmo-p1-4): overdue-explanation and missing-status filters`.

## Task 5 · Ratio numerator / population (D10: Q3, R1–R4; H1, C9, S6, F4 unchanged)

- [ ] **Step 1: failing tests.**

```python
from planner import pmo_ratio_roles  # noqa: E402


@pytest.mark.parametrize(("question", "num", "pop"), [
    ("Tỷ lệ nhiệm vụ quá hạn đã có giải trình lý do là bao nhiêu?", "explained", ["overdue"]),
    ("Tỷ lệ nhiệm vụ trọng tâm đang quá hạn là bao nhiêu?", "overdue", ["focus"]),
    ("Trong các nhiệm vụ quá hạn, bao nhiêu phần trăm là nhiệm vụ trọng tâm?", "focus", ["overdue"]),
    ("Tỷ lệ quá hạn của nhiệm vụ trọng tâm?", "overdue", ["focus"]),
    ("Tỷ lệ hoàn thành nhiệm vụ trọng tâm là bao nhiêu?", "done", ["focus"]),
    ("Tỷ lệ nhiệm vụ trọng tâm trên tổng số nhiệm vụ là bao nhiêu?", "focus", []),
    ("Tỷ lệ nhiệm vụ đã cập nhật kết quả thực hiện trong kỳ là bao nhiêu?", "reported", []),
    ("Ban nào có tỷ lệ nhiệm vụ quá hạn cao nhất?", "overdue", []),
    ("Đơn vị nào có tỷ lệ quá hạn cao nhất?", "overdue", []),
    ("Tỷ lệ nhiệm vụ quá hạn trên tổng số nhiệm vụ trọng tâm", "overdue", ["focus"]),
    ("Tỷ lệ nhiệm vụ quá hạn chưa giải trình là bao nhiêu?", "no_reason", ["overdue"]),
    ("Loại nhiệm vụ nào chiếm tỷ lệ cao nhất?", None, []),
])
def test_ratio_roles(question: str, num: str | None, pop: list[str]) -> None:
    assert pmo_ratio_roles(_nt(question)) == (num, pop)


def test_explained_ratio_sql_uses_overdue_population() -> None:
    plan, sql = _plan_sql("Tỷ lệ nhiệm vụ quá hạn đã có giải trình lý do là bao nhiêu?")
    assert "pmo_num=explained" in plan.rationale and "pmo_pop=overdue" in plan.rationale
    assert "WHERE t.is_overdue = 1" in sql  # population
    assert "NULLIF(TRIM(t.overdue_reason), '') IS NOT NULL THEN t.task_code" in sql  # numerator
    assert "AS explained_ratio" in sql and "AS so_thoa_dieu_kien_count" in sql


def test_ratio_fixture_values() -> None:
    db = load_fixture([
        {"subtask_code": "A-01", "task_code": "A", "task_type_code": "TT", "is_overdue": 1, "overdue_reason": "Chờ phê duyệt"},
        {"subtask_code": "B-01", "task_code": "B", "task_type_code": "TT", "is_overdue": 1},
        {"subtask_code": "C-01", "task_code": "C", "task_type_code": "TX", "is_overdue": 0},
    ])
    _, sql = _plan_sql("Tỷ lệ nhiệm vụ quá hạn đã có giải trình lý do là bao nhiêu?")
    assert db.execute(sql).fetchone()[:3] == (0.5, 1, 2)
    _, sql = _plan_sql("Tỷ lệ nhiệm vụ trọng tâm đang quá hạn là bao nhiêu?")
    assert db.execute(sql).fetchone()[:3] == (1.0, 2, 2)
```

- [ ] **Step 2: `pmo_ratio_roles`** in `planner.py`. The CTO verified this code on all 12 phrasings above plus one more:

```python
# D10 — numerator / population of a PMO ratio. Longer / negated forms first so a
# span is claimed once ("chưa giải trình" is not also "giải trình").
_PMO_RATIO_TERMS: tuple[tuple[str, str], ...] = (
    ("no_reason", r"chua (?:co )?giai trinh(?: ly do)?|chua co ly do|khong (?:co )?(?:giai trinh|ly do)"),
    ("explained", r"(?:da )?(?:co )?giai trinh(?: ly do)?|da co ly do"),
    ("no_status", r"chua (?:duoc )?cap nhat trang thai|chua co trang thai"),
    ("reported", r"(?:da )?(?:bao cao|cap nhat) ket qua|da co ket qua|da bao cao"),
    ("overdue", r"qua han|tre han"),
    ("focus", r"trong tam"),
    ("routine", r"thuong xuyen"),
    ("done", r"hoan thanh"),
    ("stalled", r"chua (?:co )?tien trien|khong (?:co )?tien trien"),
)
_PMO_RATIO_POPULATION = re.compile(
    r"(?:trong|tren tong so|tren) (?:so |tong so |cac |nhung )*(?:nhiem vu|hang muc)(?P<pop>[^,?.]*)"
)
_PMO_RATIO_NOUN = re.compile(r"nhiem vu|hang muc")


def _pmo_ratio_terms(text: str, offset: int = 0) -> list[tuple[int, str]]:
    found: list[tuple[int, int, str]] = []
    for key, rx in _PMO_RATIO_TERMS:
        for m in re.finditer(rx, text):
            if not any(s <= m.start() < e for s, e, _ in found):
                found.append((m.start(), m.end(), key))
    return [(s + offset, k) for s, _, k in sorted(found)]


def pmo_ratio_roles(ntext: str) -> tuple[str | None, list[str]]:
    """(numerator condition, population conditions) for a PMO ratio question.
    A condition between "tỷ lệ" and the noun "nhiệm vụ" is the numerator ("tỷ lệ
    HOÀN THÀNH nhiệm vụ trọng tâm"); otherwise the LAST condition is ("tỷ lệ nhiệm
    vụ quá hạn ĐÃ CÓ GIẢI TRÌNH"). "trong (các) / trên tổng số nhiệm vụ X" names X
    as the population explicitly."""
    anchor = re.search(r"ty le|ty trong|phan tram|%", ntext)
    if not anchor:
        return None, []
    pop_match = _PMO_RATIO_POPULATION.search(ntext)
    if pop_match:
        population = [k for _, k in _pmo_ratio_terms(pop_match.group("pop"))]
        rest = ntext[: pop_match.start()] + " " * (pop_match.end() - pop_match.start()) + ntext[pop_match.end():]
        others = [k for _, k in _pmo_ratio_terms(rest)]
        return (others[-1] if others else None), population
    noun = _PMO_RATIO_NOUN.search(ntext, anchor.end())
    terms = _pmo_ratio_terms(ntext[anchor.end():], anchor.end())
    if noun is None:
        keys = [k for _, k in terms]
        return (keys[0] if keys else None), keys[1:]
    before = [k for pos, k in terms if pos < noun.start()]
    after = [k for pos, k in terms if pos >= noun.start()]
    if before:
        return before[0], after
    return (after[-1] if after else None), after[:-1]
```

- [ ] **Step 3: planner integration.** Replace the `_ratio_anchor` / `is_ratio` lines and the `ratio_metric` if/elif with:

```python
    ratio_num, ratio_pop = pmo_ratio_roles(ratio_text)
    is_ratio = ratio_num is not None
    if is_ratio:
        tags.append(f"pmo_num={ratio_num}")
        if ratio_pop:
            tags.append("pmo_pop=" + "~".join(ratio_pop))
    ratio_metric = _PMO_RATIO_METRIC.get(ratio_num or "", "focus_task_ratio")
```

  `_PMO_RATIO_METRIC` lives in `planner_sql_nonheavy.py`; import it:

```python
_PMO_RATIO_METRIC = {
    "focus": "focus_task_ratio", "routine": "routine_task_ratio", "overdue": "overdue_ratio",
    "explained": "explained_ratio", "no_reason": "unexplained_ratio", "reported": "reported_task_ratio",
    "no_status": "no_status_ratio", "done": "done_ratio", "stalled": "stalled_ratio",
}
_PMO_CONDITION_SQL = {
    "focus": "t.task_type_code = 'TT'",
    "routine": "t.task_type_code = 'TX'",
    "overdue": "t.is_overdue = 1",
    "explained": "NULLIF(TRIM(t.overdue_reason), '') IS NOT NULL",
    "no_reason": "NULLIF(TRIM(t.overdue_reason), '') IS NULL",
    "reported": "NULLIF(TRIM(t.task_result), '') IS NOT NULL",
    "no_status": "t.task_status IS NULL",
    "done": "t.task_status = 'Hoàn thành'",
    "stalled": "t.progress_status LIKE 'Chưa có tiến triển%'",
}
```

- [ ] **Step 4: builder.**
  - Rename `_pmo_where`'s `include_type_status` to `include_condition_tags`. When it is `False`, skip `pmo_type`, `pmo_status`, `pmo_overdue`, `pmo_reason` and `pmo_progress`. Those are now represented by `pmo_num` / `pmo_pop`.
  - For `ratio` / `ratio_by_dim` with `pmo_num` in `_PMO_CONDITION_SQL`:

```python
        where = _pmo_where(tags, include_condition_tags=False)
        pops = [c for c in tags.get("pmo_pop", "").split("~") if c in _PMO_CONDITION_SQL]
        where = _combine_where(where, " AND ".join(_PMO_CONDITION_SQL[c] for c in pops) or None)
        where = _combine_where(where, followup)
        num = _pmo_count_if(_PMO_CONDITION_SQL[tags["pmo_num"]], tags)
        den = _pmo_count_expr(tags)
        metric = _PMO_RATIO_METRIC[tags["pmo_num"]]
        # SELECT ROUND(num*1.0/NULLIF(den,0),4) AS {metric}, {num} AS so_thoa_dieu_kien_count, {den} AS {den_alias}
        # ratio_by_dim: dim first, then the same three columns; ORDER BY {metric} {dir}, dim
```

  - Keep the old `pmo_metric` path only for plans without `pmo_num`.
  - Label overrides (`_TEMPLATE_FIELD_LABEL_OVERRIDES["pmo_task_tracking"]`): `so_thoa_dieu_kien_count` → "số nhiệm vụ thỏa điều kiện". Each new `*_ratio` → a Vietnamese label: "tỷ lệ đã giải trình lý do", "tỷ lệ chưa giải trình lý do", "tỷ lệ nhiệm vụ thường xuyên", "tỷ lệ chưa cập nhật trạng thái", "tỷ lệ hoàn thành", "tỷ lệ chưa có tiến triển".
  - Add the same six metrics to `metrics.yml` (formula = the numerator condition over `COUNT(DISTINCT task_code)`) so `_pmo_llm_catalog` offers them.
  - Test: `metric_family_for_column(alias) == "ratio"` for every value of `_PMO_RATIO_METRIC`.
- [ ] **Step 5:** tests pass; `pytest tests/backend/test_pmo_task_tracking.py -q` still green (C9, S6, F4 shapes). Commit `feat(pmo-p1-5): ratio numerator/population rule`.

## Task 6 · Carry-over (E1–E6)

- [ ] **Step 1: failing tests** (fixture rows carry `incurred_period`):

```python
CARRY = [
    {"subtask_code": "A-01", "task_code": "A", "lead_department": "PTSC Quảng Ngãi", "incurred_period": "GB-06/2018"},
    {"subtask_code": "B-01", "task_code": "B", "lead_department": "PTSC Quảng Ngãi", "incurred_period": "GB-12/2025"},
    {"subtask_code": "C-01", "task_code": "C", "lead_department": "Ban Công nghiệp", "incurred_period": "M"},
    {"subtask_code": "D-01", "task_code": "D", "lead_department": "Ban Công nghiệp", "incurred_period": "GB-08/2026"},
    {"subtask_code": "E-01", "task_code": "E", "lead_department": "Ban Công nghiệp", "incurred_period": "PS"},
]


def test_origin_filters() -> None:
    db = load_fixture(CARRY)
    _, sql = _plan_sql("Có bao nhiêu nhiệm vụ mới được giao tại cuộc họp giao ban kỳ này?")
    row = db.execute(sql).fetchone()
    assert row[0] == 1  # M only (D7)
    assert 1 in row[1:]  # + the same-month GB-08/2026 count for the disclosure
    _, sql = _plan_sql("Những nhiệm vụ nào tồn đọng từ các kỳ giao ban năm 2025 trở về trước?")
    assert {r[1] for r in db.execute(sql).fetchall()} == {"A", "B"}
    _, sql = _plan_sql("Nhiệm vụ nào tồn đọng qua nhiều kỳ giao ban nhất?")
    assert {r[1] for r in db.execute(sql).fetchall()} == {"A"}
    _, sql = _plan_sql("Có bao nhiêu nhiệm vụ phát sinh từ cuộc họp giao ban liền trước?")
    assert db.execute(sql).fetchone()[0] == 1
```

- [ ] **Step 2: builder WHERE** (in `_pmo_where`, always on):

```python
    origin = tags.get("pmo_origin")
    if origin in ("M", "PS"):
        clauses.append(f"t.origin_kind = '{origin}'")
    elif origin == "oldest":
        clauses.append("t.origin_period = (SELECT MIN(t2.origin_period) FROM fact_dtl_obt_task t2)")
    if re.fullmatch(r"\d{4}-\d{2}", tags.get("pmo_origin_to", "")):
        clauses.append(f"t.origin_period <= '{tags['pmo_origin_to']}'")
    if re.fullmatch(r"\d{4}-\d{2}", tags.get("pmo_origin_at", "")):
        clauses.append(f"t.origin_period = '{tags['pmo_origin_at']}'")
```

  - `scalar_count` with `pmo_origin=M` adds two columns: `(SELECT COUNT(DISTINCT t3.task_code) FROM fact_dtl_obt_task t3 WHERE t3.origin_period = SUBSTR(t3.updated_at, 1, 7)) AS so_nhiem_vu_moc_ky_nay_count` and `MAX(t.updated_at) AS ngay_cap_nhat`.
  - `detail` with any origin tag adds `t.incurred_period, t.origin_period, t.origin_age_months`, ordered `t.origin_period ASC` first.
- [ ] **Step 3: narrative.**
  - E1: `"{n} nhiệm vụ ghi 'M' — mới nêu tại cuộc họp lần này (theo Khung báo cáo giao ban). Ngoài ra {m} nhiệm vụ ghi mốc giao ban {MM/YYYY} (cùng tháng kỳ báo cáo)."` `MM/YYYY` comes from `ngay_cap_nhat`.
  - E3: `"Tồn đọng lâu nhất: {k} nhiệm vụ có từ cuộc họp {MM/YYYY} ({age} tháng tính đến kỳ báo cáo)."`
  - Scope: `"mới nêu tại cuộc họp lần này (M)"`, `"phát sinh từ cuộc họp liền trước (PS)"`, `"tồn đọng lâu nhất"`, `"có từ các kỳ giao ban năm {YYYY} trở về trước"`, `"có từ cuộc họp tháng {MM/YYYY}"`.
- [ ] **Step 4:** tests pass. Commit `feat(pmo-p1-6): carry-over questions from Khung M/PS/C codes`.

## Task 7 · Deadlines (D1–D7, F3, F5)

- [ ] **Step 1: failing tests.** Snapshot 2026-08-21; the fixture exercises D8 (multi-part) and D9 (anchor):

```python
DUE = [
    {"subtask_code": "A-01", "task_code": "A", "lead_department": "Ban Công nghiệp", "due_date": "Quý III/2026"},
    {"subtask_code": "B-01", "task_code": "B", "lead_department": "Ban Công nghiệp", "due_date": "i) 30/10/2026\nii) 15/9/2026"},
    {"subtask_code": "C-01", "task_code": "C", "lead_department": "PTSC Marine", "due_date": "Quá hạn (30/6/2025)", "is_overdue": 1},
    {"subtask_code": "D-01", "task_code": "D", "lead_department": "PTSC Marine", "due_date": "Quá hạn (31/5/2026)", "is_overdue": 1},
    {"subtask_code": "E-01", "task_code": "E", "lead_department": "PTSC Marine", "due_date": "30/6/2026"},
    {"subtask_code": "F-01", "task_code": "F", "lead_department": "PTSC Marine", "due_date": "Thường xuyên"},
    {"subtask_code": "G-01", "task_code": "G", "lead_department": "PTSC Marine", "due_date": "i) 30/6/2026\nii) Đóng"},
]


@pytest.mark.parametrize(("question", "codes"), [
    ("Liệt kê các nhiệm vụ có hạn trong Quý III/2026", {"A", "B"}),            # B via its 15/9 part (D8)
    ("Những nhiệm vụ nào sắp đến hạn trong 30 ngày tới?", {"B"}),               # 15/9 − 21/8 = 25 days (D9)
    ("Nhiệm vụ nào quá hạn lâu nhất?", {"C"}),
    ("Nhiệm vụ nào đã qua mốc hạn nhưng báo cáo chưa ghi quá hạn?", {"E"}),     # G excluded: has "Đóng"
])
def test_deadline_lists(question: str, codes: set[str]) -> None:
    db = load_fixture(DUE)
    _, sql = _plan_sql(question)
    assert {r[1] for r in db.execute(sql).fetchall()} == codes


def test_deadline_scalars() -> None:
    db = load_fixture(DUE)
    _, sql = _plan_sql("Có bao nhiêu nhiệm vụ đã quá hạn trên 6 tháng?")
    assert db.execute(sql).fetchone()[0] == 1  # C: 417 days; D: 82 days
    _, sql = _plan_sql("Có bao nhiêu hạng mục không có mốc hạn cụ thể?")
    assert db.execute(sql).fetchone()[0] == 1  # F (G has a dated part)
```

- [ ] **Step 2: builder WHERE:**

```python
_PMO_DEADLINE_EXISTS = "EXISTS (SELECT 1 FROM fact_dtl_obt_task_deadline d WHERE d.subtask_code = t.subtask_code AND {cond})"

    if re.fullmatch(r"\d{4}-Q[1-4]", tags.get("pmo_due_q", "")):
        clauses.append(_PMO_DEADLINE_EXISTS.format(cond=f"d.due_quarter = '{tags['pmo_due_q']}'"))
    if re.fullmatch(r"\d{4}-\d{2}", tags.get("pmo_due_m", "")):
        clauses.append(_PMO_DEADLINE_EXISTS.format(
            cond=f"d.due_kind IN ('date', 'month') AND d.due_date LIKE '{tags['pmo_due_m']}-%'"))
    if tags.get("pmo_due_within", "").isdigit():
        clauses.append(_PMO_DEADLINE_EXISTS.format(
            cond=f"d.is_overdue_part = 0 AND d.days_to_due BETWEEN 0 AND {int(tags['pmo_due_within'])}"))
    if tags.get("pmo_overdue_days", "").isdigit():
        clauses.append(f"t.days_overdue >= {int(tags['pmo_overdue_days'])}")
    if tags.get("pmo_overdue_oldest") == "1":
        clauses.append("t.overdue_since = (SELECT MIN(t2.overdue_since) FROM fact_dtl_obt_task t2)")
    if tags.get("pmo_due_unmarked") == "1":
        clauses.append(_PMO_DEADLINE_EXISTS.format(cond="d.is_overdue_part = 0 AND d.days_to_due < 0"))
        clauses.append("NOT " + _PMO_DEADLINE_EXISTS.format(cond="d.due_kind = 'closed'"))
    if tags.get("pmo_due_none") == "1":
        clauses.append("NOT " + _PMO_DEADLINE_EXISTS.format(cond="d.due_date IS NOT NULL"))
```

  - `detail` with any `pmo_due_*` / `pmo_overdue_days` / `pmo_overdue_oldest` / `pmo_sort` tag adds `t.overdue_since, t.days_overdue, t.updated_at`. With `pmo_overdue_*` or `pmo_sort=days_overdue`, order by `t.days_overdue DESC`.
  - Aggregate shapes with a relative tag (`pmo_due_within`, `pmo_overdue_days`) add `MAX(t.updated_at) AS ngay_cap_nhat`.
  - In `_PMO_DEADLINE_ASK` (the D2 abstain), keep only what is still unsupported: `han chot|truoc ngay|bao lau` (when not overdue). Supported forms were consumed by the parser before the abstain check runs.
  - **Update the brief-15 test that now contradicts D8/D9.** `tests/backend/test_pmo_task_tracking.py:273-274` asserts `pmo_deadline` for "đến hạn trong Quý III/2026" and "quá hạn lâu nhất". Those are supported now, so replace the two rows with still-unsupported phrasings: "Hạn chót của nhiệm vụ trọng tâm là khi nào?" and "Nhiệm vụ nào phải xong trước ngày nào?". The abstain path keeps its coverage. This is the only brief-15 assertion you may change; say so in the handback.
- [ ] **Step 3: narrative.**
  - Relative tags: summary ends with `"Mốc thời gian tính đến ngày cập nhật {dd/mm/yyyy}."`
  - D5 / `pmo_overdue_oldest`: `"Quá hạn lâu nhất: {k} nhiệm vụ, mốc hạn {dd/mm/yyyy} ({days} ngày tính đến {dd/mm/yyyy})."`
  - Every deadline scope ends with `"Hạng mục nhiều mốc hạn được tính nếu bất kỳ mốc nào thỏa; hạng mục ghi 'Thường xuyên/Liên tục/Đóng/Theo tiến độ' không có mốc cụ thể nên không tính."`
  - `pmo_due_unmarked` scope: `"đã qua mốc hạn nhưng báo cáo chưa ghi quá hạn (không tính hạng mục ghi 'Đóng')"`.
- [ ] **Step 4:** tests pass. Commit `feat(pmo-p1-7): deadline questions on normalized due dates`.

## Task 8 · Cơ quan Tổng công ty / Đơn vị thành viên (U1–U3)

- [ ] **Step 1: failing tests.**

```python
def test_unit_type_dimension_and_filter() -> None:
    db = load_fixture([
        {"subtask_code": "A-01", "task_code": "A", "lead_department": "Ban Công nghiệp", "is_overdue": 1},
        {"subtask_code": "B-01", "task_code": "B", "lead_department": "PTSC Marine", "is_overdue": 1},
        {"subtask_code": "C-01", "task_code": "C", "lead_department": "PTSC Marine", "is_overdue": 0},
    ])
    _, sql = _plan_sql("Các đơn vị thành viên có bao nhiêu nhiệm vụ quá hạn?")
    assert db.execute(sql).fetchone()[0] == 1
    plan, sql = _plan_sql("So sánh số nhiệm vụ giữa khối cơ quan Tổng công ty và các đơn vị thành viên")
    assert "pmo_dim=unit_type" in plan.rationale
    assert dict(db.execute(sql).fetchall()) == {"Đơn vị thành viên": 2, "Cơ quan Tổng công ty": 1}
    plan, _ = _plan_sql("Đơn vị thành viên nào có nhiều nhiệm vụ nhất?")
    assert "pmo_dim=lead_department" in plan.rationale and "pmo_org=member" in plan.rationale


def test_plain_ban_still_means_every_department() -> None:
    plan, sql = _plan_sql("Mỗi ban chủ trì đang phụ trách bao nhiêu nhiệm vụ?")
    assert "unit_type" not in sql
```

- [ ] **Step 2: implement.**
  - `_PMO_DIMS += ("unit_type",)`.
  - `_pmo_where`: `pmo_org=hq|member` → `t.unit_type = 'Cơ quan Tổng công ty' | 'Đơn vị thành viên'`.
  - Label: `unit_type` → "khối".
  - Count alias qualifier `co_quan_tct` / `don_vi_thanh_vien`, appended after the reason qualifier. Semantic labels: "của khối cơ quan TCT" / "của đơn vị thành viên".
  - Scope: `"khối cơ quan Tổng công ty"` / `"đơn vị thành viên"`.
- [ ] **Step 3:** tests pass. Commit `feat(pmo-p1-8): cơ quan TCT / đơn vị thành viên dimension`.

## Task 9 · Narrative: numbers a PMO reader can check

- [ ] **Step 1: failing tests** (call `pmo_postprocess_insight` directly with a stub `InsightResponse` and real rows):

```python
from pmo_narrative import pmo_postprocess_insight  # noqa: E402
from schemas import InsightResponse  # noqa: E402


def _narrate(question: str, rows: list[dict], columns: list[str]) -> str:
    plan, _ = _plan_sql(question)
    stub = InsightResponse(summary="(generic)", trends=[], anomalies=[], causes=[], actions=[], confidence=0.9)
    with request_context_scope(RequestContext(org_id=PMO)):
        return pmo_postprocess_insight(stub, rows=rows, columns=columns, planner=plan.model_dump()).summary


def test_ratio_sentence_states_fraction_with_one_decimal() -> None:
    from decimal import Decimal
    text = _narrate("Tỷ lệ nhiệm vụ quá hạn đã có giải trình lý do là bao nhiêu?",
                    [{"explained_ratio": Decimal("0.0556"), "so_thoa_dieu_kien_count": 3, "so_luong_count": 54}],
                    ["explained_ratio", "so_thoa_dieu_kien_count", "so_luong_count"])
    assert "5,6%" in text and "3/54" in text and "(generic)" not in text
    assert text.startswith("Phạm vi: quá hạn.")


def test_ratio_by_dim_states_sample_size() -> None:
    text = _narrate("Đơn vị nào có tỷ lệ quá hạn cao nhất?",
                    [{"lead_department": "Ban NCPT", "overdue_ratio": 0.5, "so_thoa_dieu_kien_count": 7, "so_luong_count": 14},
                     {"lead_department": "PV Security", "overdue_ratio": 0.3333, "so_thoa_dieu_kien_count": 1, "so_luong_count": 3}],
                    ["lead_department", "overdue_ratio", "so_thoa_dieu_kien_count", "so_luong_count"])
    assert "50,0% (7/14" in text
```

- [ ] **Step 2: implement in `pmo_narrative.py`.**
  - `_fmt(value, column)`:
    - `Decimal` → `float`.
    - `column.endswith("_ratio")` → `f"{v*100:.1f}%"` with a comma decimal.
    - Otherwise an integer with `.` thousands.
    - Drop the `value <= 1` guess. It broke on `Decimal` and on counts of 0/1.
  - New `ratio` branch: `"{label}: {pct} ({num}/{den} {noun})."`. If `num == 0`, append `"Chưa có nhiệm vụ nào thỏa điều kiện trong kỳ báo cáo này."` (H1).
  - `ratio_by_dim` leader sentence: `"{head} cao nhất với {pct} ({num}/{den} nhiệm vụ)."` If `den < 5`, add `" — mẫu nhỏ, cần thận trọng khi so sánh."`
  - `scope_sentence`, for ratio shapes: list the `pmo_pop` conditions and entity filters. The numerator is described in the sentence, not the scope. Labels: overdue → "quá hạn", focus → "nhiệm vụ trọng tâm", routine → "nhiệm vụ thường xuyên", explained → "đã có giải trình lý do", no_reason → "chưa giải trình lý do", reported → "đã báo cáo kết quả", no_status → "chưa cập nhật trạng thái", done → "hoàn thành", stalled → "chưa có tiến triển".
  - `entity_summary` headline: add `"; {explained}/{overdue} nhiệm vụ quá hạn đã có giải trình"`. That needs `COUNT(DISTINCT CASE WHEN t.is_overdue = 1 AND NULLIF(TRIM(t.overdue_reason), '') IS NOT NULL THEN t.task_code END) AS so_nhiem_vu_qua_han_da_giai_trinh_count` in the `entity_summary` SQL, plus a label entry.
  - ISO → `dd/mm/yyyy` helper for all dates in narrative text.
- [ ] **Step 3:** tests pass; golden P0 still 37/37. Commit `feat(pmo-p1-9): fractions, sample size and date anchors in PMO narrative`.

## Task 10 · Follow-ups carry the new filters

- [ ] **Step 1: failing test.** Two-turn, same shape as golden M2a/M2b: "Ban Thương mại có bao nhiêu nhiệm vụ quá hạn chưa giải trình lý do?" → "Vậy còn Ban Pháp chế thì sao?". The second plan must carry `pmo_reason=missing`. Build `conversation_context` as `test_pmo_task_tracking.py` does for M2b.
- [ ] **Step 2:** in `_apply_pmo_context_followup_to_fallback`, extend the carried keys:

```python
_PMO_CARRIED_TAGS = (
    "pmo_type", "pmo_overdue", "pmo_status", "pmo_metric", "pmo_num", "pmo_pop", "pmo_reason",
    "pmo_origin", "pmo_origin_to", "pmo_origin_at", "pmo_due_q", "pmo_due_m", "pmo_due_within",
    "pmo_overdue_days", "pmo_overdue_oldest", "pmo_due_unmarked", "pmo_due_none", "pmo_org", "pmo_unit",
)
```

  Do **not** carry `pmo_code` / `pmo_subcode`: a new entity replaces the lookup.
- [ ] **Step 3:** golden M1–M3 still pass. Commit `fix(pmo-p1-10): carry P1 filters through entity-swap follow-ups`.

## Task 11 · Content summary with citations (flag-off LLM surface, D6)

**Why:** "Vì sao Ban X quá hạn?" today returns the right rows (N1). A leader wants three sentences, not a table. **Guarded like `dashboard_summary`:** every point cites a subtask code from the rows, every digit must appear in the cited rows, and it fails open to the deterministic answer.

**Files:** create `backend/pmo_content_summary.py`; modify `backend/config.py` (`PMO_CONTENT_SUMMARY_ENABLED: bool = False`), `backend/routers/_query_pipeline.py`, `docs/llm-surface-matrix.md`.

- [ ] **Step 1: failing tests** (mock the LLM client only):

```python
import asyncio  # noqa: E402

import pmo_content_summary as pcs  # noqa: E402

ROWS = [
    {"subtask_code": "2026-001-01", "lead_department": "Ban Công nghiệp", "overdue_reason": "Thiếu 3 ứng viên đạt yêu cầu"},
    {"subtask_code": "2026-001-02", "lead_department": "Ban Công nghiệp", "overdue_reason": "Chờ TCT phê duyệt phương án"},
]


def test_summary_keeps_only_cited_grounded_points(monkeypatch) -> None:
    async def fake_llm(**_):
        return ('{"points": ['
                '{"text": "Thiếu nhân sự: thiếu 3 ứng viên đạt yêu cầu.", "codes": ["2026-001-01"]},'
                '{"text": "Chờ phê duyệt từ TCT.", "codes": ["2026-001-02"]},'
                '{"text": "Chậm 45 ngày do thời tiết.", "codes": ["2026-001-01"]},'
                '{"text": "Không trích dẫn.", "codes": ["2026-999-01"]}]}')
    monkeypatch.setattr(pcs, "_call_llm", fake_llm)
    monkeypatch.setattr(pcs.settings, "PMO_CONTENT_SUMMARY_ENABLED", True)
    points = asyncio.run(pcs.summarize(ROWS, ["overdue_reason"]))
    assert points == ["Thiếu nhân sự: thiếu 3 ứng viên đạt yêu cầu. (2026-001-01)",
                      "Chờ phê duyệt từ TCT. (2026-001-02)"]


def test_summary_is_off_by_default(monkeypatch) -> None:
    async def boom(**_):
        raise AssertionError("LLM must not be called when the flag is off")
    monkeypatch.setattr(pcs, "_call_llm", boom)
    assert asyncio.run(pcs.summarize(ROWS, ["overdue_reason"])) is None
```

- [ ] **Step 2: implement.**

```python
"""PMO content summary — LLM digest of the report text a PMO detail answer returned.

Flag-off by default (brief 16, D6: PTSC report text must not reach an external LLM
without the owner's sign-off). Guards: every point cites ≥1 subtask_code present in
the rows; every digit in a point appears in the text of the rows it cites; ≤5
points; any failure drops the point, zero points → None (caller keeps the
deterministic answer). Never raises into the query path.
"""
from __future__ import annotations

import asyncio
import json
import logging
import re
from typing import Any

from config import settings

logger = logging.getLogger(__name__)
PROMPT_VERSION = "pmo-content-summary-v1"
_MAX_ROWS = 40
_MAX_CHARS = 500
_SYSTEM = (
    "Bạn tóm tắt nội dung báo cáo giao ban của một tổng công ty. Chỉ dùng đúng văn bản được cung cấp, "
    "không suy diễn nguyên nhân, không thêm số liệu. Trả về DUY NHẤT JSON "
    '{"points": [{"text": str (≤ 30 từ), "codes": [subtask_code, ...]}]}, tối đa 5 ý, '
    "mỗi ý gom các hạng mục có cùng nội dung và trích mã hạng mục làm dẫn chứng."
)


async def _call_llm(*, system_prompt: str, user_prompt: str) -> str:
    from llm import generate_text_sync  # llm.py has no async text helper; same call report_review uses
    return await asyncio.to_thread(generate_text_sync, kind="insight", system_prompt=system_prompt,
                                   user_prompt=user_prompt, temperature=0.1, max_output_tokens=900)


def _digits(text: str) -> set[str]:
    return set(re.findall(r"\d+(?:[.,]\d+)?", text))


async def summarize(rows: list[dict[str, Any]], text_columns: list[str]) -> list[str] | None:
    if not getattr(settings, "PMO_CONTENT_SUMMARY_ENABLED", False) or not rows or len(rows) > _MAX_ROWS:
        return None
    by_code: dict[str, str] = {}
    payload = []
    for r in rows:
        code = str(r.get("subtask_code") or "")
        texts = {c: str(r.get(c) or "")[:_MAX_CHARS] for c in text_columns if str(r.get(c) or "").strip()}
        if code and texts:
            by_code[code] = " ".join(texts.values())
            payload.append({"subtask_code": code, "lead_department": r.get("lead_department"), **texts})
    if not payload:
        return None
    try:
        raw = await asyncio.wait_for(
            _call_llm(system_prompt=_SYSTEM, user_prompt=json.dumps(payload, ensure_ascii=False)), timeout=8.0)
        points = json.loads(raw[raw.find("{"): raw.rfind("}") + 1]).get("points", [])
    except Exception:
        logger.warning("pmo_content_summary_failed; deterministic answer kept")
        return None
    out: list[str] = []
    for p in points[:5]:
        text = str((p or {}).get("text") or "").strip()
        codes = [c for c in (p or {}).get("codes") or [] if c in by_code]
        if not text or not codes or len(codes) != len((p or {}).get("codes") or []):
            continue
        source = " ".join(by_code[c] for c in codes)
        if not _digits(text) <= _digits(source):
            continue
        out.append(f"{text} ({', '.join(codes)})")
    return out or None
```

- [ ] **Step 3: hook.** In `_resolve_postprocess_results`, PMO only, when `pmo_shape=detail` and `pmo_content` includes `reason`, `comments`, `recommendation` or `result`: `points = await pmo_content_summary.summarize(rows, <content columns of those tags>)`. If points, set `insight.trends = ["✨ Tóm tắt bởi AI (trích từ báo cáo):", *points]` **after** `_pmo_finalize`. It clears trends today, so the order matters.
- [ ] **Step 4:** docs row in `llm-surface-matrix.md`:

  | Surface | When | Model · timeout | Data sent | Fallback | Numbers | UI label | Status |
  |---|---|---|---|---|---|---|---|
  | **pmo_content_summary** | PMO detail answer asking vì sao / ý kiến / kiến nghị / kết quả, ≤ 40 rows | insight · 8s | subtask_code, lead_department, the asked text columns (≤ 500 chars each) | deterministic list | digit-gate + citation-gate | "✨ Tóm tắt bởi AI (trích từ báo cáo)" | **OFF** (`PMO_CONTENT_SUMMARY_ENABLED=false`) until the owner signs off (D6) |

- [ ] **Step 5:** tests pass. Commit `feat(pmo-p1-11): cited content summary (flag off)`.

## Task 12 · "Báo cáo giao ban Ban X" artifact + button

**Why:** the customer's own pain is repetitive reporting (survey). This produces the Khung layout for one Ban in one click: deterministic, evidenced, exportable.

**Files:** create `backend/pmo_meeting_brief.py`, `frontend/src/components/PmoMeetingBriefButton.tsx`; modify `backend/artifact_store.py`, `backend/routers/agents.py`, `frontend/src/api.ts`, `frontend/src/AppShell.tsx`, `frontend/src/components/ArtifactsPanel.tsx`, `frontend/src/types.ts`.

- [ ] **Step 1: failing backend tests** (SQLite, synthetic):

```python
def test_meeting_brief_sections_and_counts(monkeypatch) -> None:
    import pmo_meeting_brief as pmb
    db = load_fixture([
        {"subtask_code": "A-01", "task_code": "A", "lead_department": "Ban Tài chính Kế toán", "task_type_code": "TT",
         "is_overdue": 1, "due_date": "Quá hạn (30/6/2026)", "task_result": "Đã trình <b>HĐQT</b>",
         "next_plan": "Ngày 30/9/2026: phê duyệt", "incurred_period": "GB-03/2025"},
        {"subtask_code": "B-01", "task_code": "B", "lead_department": "Ban Tài chính Kế toán", "task_type_code": "TX",
         "proposed_recommendation": "Đề nghị TCT cho ý kiến", "task_force_comments": "Đẩy nhanh"},
        {"subtask_code": "C-01", "task_code": "C", "lead_department": "PTSC Marine"},
    ])
    monkeypatch.setattr(pmb, "_query", lambda sql: _sqlite_rows(db, sql))
    brief = pmb.build("Ban Tài chính Kế toán")
    assert brief["overview"] == {"tasks": 2, "subtasks": 2, "focus": 1, "overdue": 1, "overdue_unexplained": 1,
                                 "no_status": 2, "stalled": 0, "carried_over": 1}
    titles = [s["title"] for s in brief["sections"]]
    assert titles == ["Việc thực hiện trong tháng", "Kế hoạch thực hiện tiếp theo",
                      "Giải trình quá hạn và đề xuất", "Ý kiến Tổ công tác",
                      "Tồn đọng từ các kỳ trước", "Cần bổ sung trước giao ban"]
    with pytest.raises(pmb.UnknownDepartment):
        pmb.build("Ban Không Tồn Tại")


def test_meeting_brief_html_escapes_report_text() -> None:
    import pmo_meeting_brief as pmb
    html = pmb.render_html({"department": "Ban <X>", "snapshot": "2026-08-21", "overview": {},
                            "sections": [{"title": "t", "items": [{"code": "A-01", "text": "<script>alert(1)</script>"}]}]})
    assert "<script>alert" not in html and "&lt;script&gt;" in html and "Ban &lt;X&gt;" in html


def _sqlite_rows(db: sqlite3.Connection, sql: str) -> list[dict]:
    cur = db.execute(sql)
    cols = [c[0] for c in cur.description]
    return [dict(zip(cols, r)) for r in cur.fetchall()]
```

- [ ] **Step 2: implement `backend/pmo_meeting_brief.py`.** Deterministic, no LLM. Sections follow the Khung: *Việc thực hiện trong tháng / Kế hoạch thực hiện tiếp theo / Đề xuất hoặc giải trình lý do quá hạn*, plus Tổ công tác, carry-over and data gaps.

```python
"""Per-Ban meeting report (Khung báo cáo giao ban layout) — deterministic, no LLM.
Every item cites its subtask_code; report text is HTML-escaped on render."""
from __future__ import annotations

import asyncio
import html
from typing import Any

from planner_text import sql_safe  # same quoting helper the PMO builders use

_COLS = ("subtask_code, task_code, subtask_name, task_type_code, is_overdue, due_date, task_status, "
         "progress_status, task_result, next_plan, overdue_reason, proposed_recommendation, "
         "task_force_comments, incurred_period, origin_period, origin_age_months, updated_at, reporting_month, reporting_year")


class UnknownDepartment(ValueError):
    pass


def _query(sql: str) -> list[dict[str, Any]]:
    from config import settings
    from data_connector import build_data_connector
    rows, _ = asyncio.run(build_data_connector(settings.DB_PATH).execute(sql))
    return rows


def _txt(v: Any) -> str:
    return str(v or "").strip()


def build(department: str) -> dict[str, Any]:
    known = {r["lead_department"] for r in _query("SELECT DISTINCT lead_department FROM fact_dtl_obt_task")}
    if department not in known:
        raise UnknownDepartment(department)
    rows = _query(f"SELECT {_COLS} FROM fact_dtl_obt_task "
                  f"WHERE lead_department = '{sql_safe(department)}' ORDER BY task_code, subtask_code")
    snapshot = max((_txt(r["updated_at"]) for r in rows), default="")
    prior_year_end = f"{int(snapshot[:4]) - 1}-12" if snapshot else "0000-00"
    tasks = lambda pred: len({r["task_code"] for r in rows if pred(r)})  # noqa: E731
    overview = {
        "tasks": tasks(lambda r: True),
        "subtasks": len(rows),
        "focus": tasks(lambda r: r["task_type_code"] == "TT"),
        "overdue": tasks(lambda r: r["is_overdue"] == 1),
        "overdue_unexplained": tasks(lambda r: r["is_overdue"] == 1 and not _txt(r["overdue_reason"])),
        "no_status": tasks(lambda r: r["task_status"] is None),
        "stalled": tasks(lambda r: _txt(r["progress_status"]).startswith("Chưa có tiến triển")),
        "carried_over": tasks(lambda r: bool(r["origin_period"]) and r["origin_period"] <= prior_year_end),
    }
    item = lambda r, text: {"code": r["subtask_code"], "name": _txt(r["subtask_name"]), "text": text}  # noqa: E731
    sections = [
        {"title": "Việc thực hiện trong tháng",
         "items": [item(r, _txt(r["task_result"]) or "(chưa báo cáo kết quả)") for r in rows]},
        {"title": "Kế hoạch thực hiện tiếp theo",
         "items": [item(r, _txt(r["next_plan"])) for r in rows if _txt(r["next_plan"])]},
        {"title": "Giải trình quá hạn và đề xuất",
         "items": [item(r, f"Quá hạn — {_txt(r['overdue_reason']) or '(chưa giải trình lý do)'}")
                   for r in rows if r["is_overdue"] == 1]
                  + [item(r, f"Đề xuất: {_txt(r['proposed_recommendation'])}")
                     for r in rows if _txt(r["proposed_recommendation"])]},
        {"title": "Ý kiến Tổ công tác",
         "items": [item(r, _txt(r["task_force_comments"])) for r in rows if _txt(r["task_force_comments"])]},
        {"title": "Tồn đọng từ các kỳ trước",
         "items": [item(r, f"Có từ {_txt(r['incurred_period'])} ({r['origin_age_months']} tháng)")
                   for r in rows if r["origin_period"] and r["origin_period"] <= prior_year_end]},
        {"title": "Cần bổ sung trước giao ban",
         "items": [item(r, "Chưa cập nhật trạng thái") for r in rows if r["task_status"] is None]
                  + [item(r, "Quá hạn nhưng chưa giải trình lý do")
                     for r in rows if r["is_overdue"] == 1 and not _txt(r["overdue_reason"])]},
    ]
    return {"department": department, "snapshot": snapshot, "overview": overview, "sections": sections}


_OVERVIEW_LABELS = {
    "tasks": "nhiệm vụ", "subtasks": "hạng mục", "focus": "nhiệm vụ trọng tâm", "overdue": "nhiệm vụ quá hạn",
    "overdue_unexplained": "quá hạn chưa giải trình", "no_status": "chưa cập nhật trạng thái",
    "stalled": "chưa có tiến triển", "carried_over": "tồn đọng từ năm trước",
}


def render_html(brief: dict[str, Any]) -> str:
    e = html.escape
    facts = " · ".join(f"{v} {_OVERVIEW_LABELS.get(k, k)}" for k, v in brief.get("overview", {}).items())
    parts = [f"<h1>Báo cáo giao ban — {e(brief['department'])}</h1>",
             f"<p class='meta'>Dữ liệu cập nhật {e(brief.get('snapshot') or '')} · {e(facts)}</p>"]
    for section in brief["sections"]:
        items = "".join(f"<li><strong>{e(i['code'])}</strong> {e(i.get('name') or '')}: {e(i['text'])}</li>"
                        for i in section["items"]) or "<li>(không có)</li>"
        parts.append(f"<h2>{e(section['title'])}</h2><ul>{items}</ul>")
    return "<meta charset='utf-8'><style>body{font-family:system-ui;max-width:900px;margin:2rem auto}" \
           "li{margin:.3rem 0}.meta{color:#555}</style>" + "".join(parts)
```


  **Artifact.**
  - `ARTIFACT_TYPES += ("pmo_meeting_brief",)`. The Postgres CHECK constraint is rebuilt from the tuple at runtime in `_ensure_pg_tables`, so no migration is needed. Confirm with the PG lane.
  - At the top of `export_artifact_html`: `if artifact.type == "pmo_meeting_brief": return pmo_meeting_brief.render_html(artifact.content)`.
  - `create_artifact(type="pmo_meeting_brief", title=f"Báo cáo giao ban — {dept} — dữ liệu {dd/mm/yyyy}", summary=<overview sentence>, content_json=brief, evidence=[{"source_type": "sql", "source_ref": <the SELECT>, "citation": "fact_dtl_obt_task", "confidence": 1.0}], lineage={"snapshot": snapshot, "cache_key": CACHE_KEY_VERSION, "prompt_version": "none-deterministic"})`.

  **Endpoints** in `routers/agents.py`. Both are `_require_member`, PMO-only (400 otherwise):
  - `GET /api/agents/pmo-meeting-brief/departments` → sorted distinct `lead_department`.
  - `POST /api/agents/pmo-meeting-brief/run {department}` → `asyncio.to_thread(build)` → artifact → `{"artifact_id", "title", "overview"}`. `UnknownDepartment` → 404.

- [ ] **Step 3: FE.**
  - `api.ts`: `listPmoDepartments()` and `runPmoMeetingBrief(department)`, following `runDataQualityAgent`'s pattern.
  - `PmoMeetingBriefButton.tsx`: a button "Báo cáo giao ban" that opens a small popover. It lists departments, shows a "Tạo báo cáo" action with a pending state, then calls `exportArtifactAsHtml(artifact_id)`, and shows errors via the existing toast / inline pattern.
  - Mount it in `AppShell.tsx` right after the mechanical `Chat | Tổng quan` toggle block: `{workspaceOrg?.industry === 'pmo_task_tracking' && !isSetupRoute && <PmoMeetingBriefButton />}`.
  - `ArtifactsPanel.tsx`: `typeLabel('pmo_meeting_brief') = 'Báo cáo giao ban'`, plus the filter chip. `types.ts`: extend the artifact `type` union.
  - Vitest: the button renders only for PMO; clicking run calls the API and then the export.
- [ ] **Step 4: real-data smoke** (paste in the handback). Ban Tài chính Kế toán on the snapshot must show: **22 nhiệm vụ · 27 hạng mục · 10 trọng tâm · 5 quá hạn · 5 quá hạn chưa giải trình · 19 chưa cập nhật trạng thái · 0 chưa có tiến triển · 9 tồn đọng từ năm trước**. Also 12 result items with text, 11 plans, 2 recommendations, 6 Tổ công tác comments.
- [ ] **Step 5:** commit `feat(pmo-p1-12): per-Ban meeting report artifact + button`.

## Task 13 · Report-review agent hardening

- [ ] **Step 1: failing tests.**
  - `REPORT_REVIEW_ENABLED` off → `POST /api/agents/report-review/run` returns 404, and `/modes` returns `{"modes": []}`.
  - Non-PMO template → 400.
  - `overdue_reason_class` SQL selects `is_overdue = 1` rows whose `overdue_reason`, `execution_summary` or `task_force_comments` is non-empty. That is 13 reason rows today, too few for a demo.
  - A verdict whose `evidence` is not a (normalized, case-insensitive) substring of the row's text gets `"evidence_verified": False`, and is excluded from `category_breakdown`. Mock `generate_text_sync` only.
- [ ] **Step 2: implement:**
  - `REPORT_REVIEW_ENABLED: bool = False` in `config.py`.
  - A template gate in both endpoints.
  - The widened SELECT, sending the three text columns.
  - Evidence verification in `run()`, using `normalize_text` on both sides.
  - Update the `llm-surface-matrix.md` row: add *"flag `REPORT_REVIEW_ENABLED` (default off, D6); evidence substring-verified"*.
- [ ] **Step 3:** commit `fix(pmo-p1-13): gate and ground the report-review agent`.

## Task 14 · Hygiene

- [ ] `metrics.yml`: the `overdue_count` description mentions `delayed_count`, which doesn't exist. Rewrite it to describe `is_overdue`.
- [ ] `semantic.py` `_TEMPLATE_FIELD_LABEL_OVERRIDES["pmo_task_tracking"]`: add labels for every new column. `overdue_since` "quá hạn từ ngày", `days_overdue` "số ngày quá hạn", `origin_period` "có từ kỳ giao ban", `origin_age_months` "số tháng tồn đọng", `unit_type` "khối", `ngay_cap_nhat` "ngày cập nhật", `updated_at` "ngày cập nhật", `incurred_period` "phát sinh".
- [ ] Starter questions (`templates/pmo_task_tracking/starter_questions.json`): replace one count starter with **"Những nhiệm vụ nào quá hạn nhưng chưa giải trình lý do?"** and one with **"Nhiệm vụ nào tồn đọng qua nhiều kỳ giao ban nhất?"**. These are the two demo "wow" answers. Keep the file's shape.
- [ ] Commit `chore(pmo-p1-14): labels, metric description, starters`.

## Task 15 · Gates and handback

- [ ] Reload the dataset with the new loader, restart the BE, `rm -rf .cache`.
- [ ] Run all 8 gates from the top of this brief. **`--strict-all` must be 70/70.**
- [ ] `git push origin feature/pmo-task-tracking`. **No PR into v7.**
- [ ] Handback note:
  - baseline vs final eval summary
  - gate outputs (pass counts)
  - the Ban TCKT smoke numbers
  - the list of shared changes, each with its guard test
  - any golden item you believe is wrong, with evidence
  - anything you deferred and why

---

## Part B · v7 port pack (separate branch, after Part A is handed back)

These P0-round fixes are template-agnostic and would help the live mechanical pilot. They ride on the PMO branch today, so the mechanical tenant never gets them. Port them as **one PR into `v7-fast-track` from `fix/shared-narrative-from-pmo`**, branched off v7 HEAD. The CTO decides the merge.

| # | Change (on `feature/pmo-task-tracking`) | File |
|---|---|---|
| B1 | "ít … nhất" with ≤ 5 words between (`Máy nào có ít lỗi nhất?`) | `planner_intent.is_ascending_rank_question` |
| B2 | ascending-question headline frames the minimum, not "đang dẫn đầu" | `insight.build_deterministic_insight_payload` |
| B3 | a list answer without numbers: no filler cause / action | `insight.build_deterministic_insight_payload` |
| B4 | categorical bar = ranking wording (no "điểm đầu → điểm cuối tăng X%"); no doubled "theo" | `insight._build_chart_description` |
| B5 | no chart for a single row; chart title from labels instead of "Xu hướng chỉ số chính" | `insight._fallback_chart_configs`, `generate_chart_configs` |
| B6 | decision explanation no longer says "máy, khách hàng, sản phẩm" to every template | `sql_engine._decision_metadata` |
| B7 | metric display-label fallback from `metrics.yml` | `metric_registry.template_metric_labels` + its caller |
| B8 | `/api/suggestions` template starters first — **do together with the separate tenant-scope fix** (that endpoint currently returns every tenant's frequent questions, unauthenticated) | `routers/ops.py` |

**Not in the pack; CTO decision needed:** Task 2's catalog scoping generalized to every non-heavy template. The mechanical LLM planner is offered the same heavy-inclusive catalog. This is a Tier-2 heavy-first item, and its trigger ("next QA instance") has now fired on PMO.

**Gate for Part B:**
- Planner + deterministic SQL for the golden sets of all 4 v7 templates must be **byte-identical** before and after, with the LLM off. Same `.env`, `OPENAI_API_KEY=` for both runs. The CTO ran this comparison for the PMO branch on 2026-09-12: 55/55 identical.
- Mechanical narratives / chart descriptions for the 25 mechanical golden questions are diffed and each change listed in the PR.
- demo 9/9, CI green.
- Scoped mechanical-eval wrapper (use it instead of the bare script on this Mac):

```python
import argparse, asyncio, importlib.util, os, sys
root = os.getcwd()
sys.path[:0] = [root, os.path.join(root, "backend")]
spec = importlib.util.spec_from_file_location("m", "tests/eval/mechanical_manufacturing_eval.py")
m = importlib.util.module_from_spec(spec); spec.loader.exec_module(m)
from request_context import RequestContext, request_context_scope
async def main():
    with request_context_scope(RequestContext(org_id="mechanical_manufacturing")):
        await m.run(argparse.Namespace(connector="sqlite"))
asyncio.run(main())
```

## Out of scope (brief 17, pre-pilot prod path)

- Tenant provisioning, import (Trino JSON / Excel) calling `pmo_normalize.derive`, and a PMO dashboard. `tenant_provisioner`, `data_uploader` and `dashboard` don't know PMO yet. Today data only loads by script into `public` of the local `default` org.
- Multi-snapshot trend questions (`pmo_single_snapshot` abstain stays) over `pmo_task_snapshot_history`.
- Linking Mục tiêu TCT ↔ NVTT (the customer's ERD adds those tables later).
