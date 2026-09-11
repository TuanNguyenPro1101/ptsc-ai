# 15 · Dev Brief — PMO task-tracking P0 (pre-demo trust fixes)

**Date:** 2026-09-11 · **Author:** CTO · **For:** dev (the session that built `templates/pmo_task_tracking/`)

> **For agentic workers:** execute task-by-task (superpowers:executing-plans or subagent-driven-development). Steps use `- [ ]` checkboxes. Every task is TDD: write the failing test, watch it fail, implement, watch it pass, commit.

**Goal:** make every P0 item of the PMO golden set pass (the demo gate), so a PTSC PMO user never sees a wrong number, a silently dropped filter, or off-template vocabulary.

**Architecture:** stay inside the existing PMO deterministic path (`_pmo_heuristic_plan` → `plan.rationale` `pmo_*` tags → `_pmo_task_tracking` builder), add one PMO-only narrative post-processor, and fix two places where shared infrastructure silently drops PMO context. No LLM prompt changes.

**Spec / evidence:** the CTO review (chat, 2026-09-11), the golden set [templates/pmo_task_tracking/eval_golden_set.jsonl](../ptsc-chat-data/templates/pmo_task_tracking/eval_golden_set.jsonl) (49 items, 37 P0 / 12 P1, expected values computed from reference SQL on the real snapshot), the eval runner [tests/eval/pmo_task_tracking_eval.py](../ptsc-chat-data/tests/eval/pmo_task_tracking_eval.py), and the customer's own documents in `~/Downloads/PTSC-HDP26/`: `[HDP26-WMR] Analysis - Work Management Report.xlsx` (sheet **Metrics list-NVTT**, Ban KHĐT's metric definitions) and `1.1. Khung báo cáo giao ban CQTCT.docx` (the meeting report template: M/PS/C codes, the "Chưa có tiến triển" rule, mandatory overdue explanation).

---

## ⛔ Read first — non-negotiables

- **TARGET BRANCH: `feature/pmo-task-tracking`**, created off `v7-fast-track` HEAD `fb9a6bb`. Your PMO work currently sits **uncommitted on the `v7-fast-track` working tree**, and that branch auto-deploys to prod. Task 0 moves it. **You do NOT push to `v7-fast-track`.** CTO re-runs the full gates on your branch; CTO/owner decides the merge.
- **Never commit customer data or stray outputs:** the Trino JSON export, `backend/docs/`, `docs/demo-9q-local-verify*.json`, `.claude/`. `scripts/load_pmo_dataset.py` and the golden set are fine (no row-level data; the golden set holds only aggregates, task codes and department names).
- No Stripe files. Never `--no-verify`, never amend, never force-push. Commit trailer: `Co-Authored-By: Claude Opus 5 <noreply@anthropic.com>`.
- **One cache bump for the whole branch:** `CACHE_KEY_VERSION = "sql-v108-pmo-p0-task-grain"` in [backend/cache.py](../ptsc-chat-data/backend/cache.py). Do it in Task 0 so every iteration runs on a fresh namespace, and **`rm -rf ptsc-chat-data/.cache/` before each eval run** (a stale cache hides your change; see Task 7 for why this bit you already).
- **PMO-gated by default.** Every change must sit behind `template == "pmo_task_tracking"` (or a `pmo_*` tag, which only PMO plans carry). Anything that changes behaviour for heavy/commerce/real_estate/mechanical must be listed in the PR under "Shared changes", with a test. Task 9 audits the ones already in your WIP. **The mechanical pilot is live; a regression there outranks any PMO win.**
- **Never monkeypatch the function under test.** Assert the real function.
- **Backend has no hot reload locally.** After a code change: kill by port and restart (see [docs/runbook/local-dev-mac.md](../ptsc-chat-data/docs/runbook/local-dev-mac.md)).
- **Gates before hand-back** (from `ptsc-chat-data/`):
  `ruff check backend/ tests/ scripts/ --select E,F,W --ignore E501,E402` ·
  `pytest tests/backend -q` (baseline 1870) ·
  `docker compose down -v && docker compose up -d --wait postgres && DATABASE_URL=postgresql://ptsc:ptsc@localhost:5432/ptsc_ai pytest tests/backend -m postgres -q` (fresh volume, `.env` aside, to match CI) ·
  `python scripts/check_schema_sync.py --all` ·
  `python scripts/verify_demo_9q_local.py` (9/9) ·
  `python tests/eval/mechanical_manufacturing_eval.py --connector sqlite` (no regression vs `v7-fast-track`) ·
  `cd frontend && npm run test:run && npm run build` ·
  **NEW:** `python tests/eval/pmo_task_tracking_eval.py --priority P0 --strict` → **37/37** (after re-loading the dataset: `python scripts/load_pmo_dataset.py "<path to the Trino JSON>"`; note the `--wait` fresh volume above wipes it).

## Context — what the customer will actually do

PTSC's PMO users (Ban KHĐT, Phòng TKTH, Tổ công tác) don't need counting. They prepare the monthly/bi-weekly *giao ban* and chase the tasks that need a leader's decision. Their own survey lists the pain: repetitive reporting, inconsistent numbers between reports, no history. So the first thing they do in a demo is **compare ORCA's numbers with their own NVTT report**, then ask *why* something is late and *what the Tổ công tác said*.

Baseline on the real snapshot (2026-09-11, local BE :8010): **P0 7/37, P1 0/12.** The six starter questions all fail at least one check.

## Decisions (locked by CTO; D1 pending the owner's confirmation with Ban KHĐT — do not start Task 1 until confirmed)

- **D1: "nhiệm vụ" = one `task_code`; "nhiệm vụ thành phần / hạng mục" = one subtask row.** Ban KHĐT's metric list defines both separately ("Số lượng nhiệm vụ trọng tâm" vs "Số lượng nhiệm vụ thành phần"). Real data: 389 tasks / 461 rows; Trọng tâm 163 tasks (235 rows); quá hạn 54 (61); Ban Công nghiệp 19 (28). Department, group, type, `is_overdue` and "has result" are **constant within every task** (verified), so `COUNT(DISTINCT task_code)` under the same WHERE is unambiguous. Status is mixed within 9 tasks; rule: a task counts under a status if any of its subtasks has it.
- **D2: until due dates are normalized (P1), deadline / duration / cross-period questions get an honest capability-gap answer.** Never an unfiltered list.
- **D3: every PMO answer states its scope first** ("Phạm vi: Ban Công nghiệp · quá hạn."). A mis-parsed filter must be visible, not silent.

## Root causes (verified 2026-09-11)

| Golden items | Symptom | Root cause |
|---|---|---|
| S1–S4, S6, C1, C3–C5, C9, F8, F10, F14, M1a | numbers ≠ Ban KHĐT's (Ban Công nghiệp 28 vs 19; S3 top = 9 vs a 7/7 tie) | every builder counts `COUNT(*)` subtask rows ([planner_sql_nonheavy.py](../ptsc-chat-data/backend/planner_sql_nonheavy.py) `_pmo_task_tracking`) |
| F1, F2, E1–E3 | "… Ban TCKT để báo cáo **giao ban**" returns all 27 departments | dim regex alternative `o ban` has no word boundary, so it matches inside "gia**o ban**" → `dim=lead_department` → the named department's filter is dropped ([planner.py:751](../ptsc-chat-data/backend/planner.py:751)). Same for "ch**o ban** lãnh đạo". |
| F9 (passes by luck) | "**Nhóm công việc** Đầu tư có bao nhiêu nhiệm vụ quá hạn?" returns an overdue ranking of all groups; "Đầu tư" merely tops it | the dimension noun "nhóm công việc" sets `dim=task_group_name`, and `if groups and dim != "task_group_name"` then drops the named group. Same for "**Ban chủ trì** Ban Công nghiệp có bao nhiêu nhiệm vụ?" |
| F4 | "tỷ lệ quá hạn" answered with a count | `_ratio_anchor` only knows "trọng tâm"/"báo cáo" ([planner.py:848](../ptsc-chat-data/backend/planner.py:848)) |
| F6 | "tự đánh giá … nhưng Tổ công tác đánh giá khác" → list of on-track tasks | no self-vs-board comparison filter |
| F11, F13 | 409 "Bạn muốn so sánh chỉ số nào? (ví dụ: doanh thu, OEE, tỷ lệ giao đúng hạn)" | `_DANGLING_REFINEMENT_MARKERS` matches "so với" in an empty session, hard-coded heavy/mechanical examples ([routers/query.py:116](../ptsc-chat-data/backend/routers/query.py:116), raised at :797 and :1403) |
| F12 | "Doanh thu của PTSC Marine…" → "Số lượng nhiệm vụ hiện tại là 17" | `bao nhieu` + department → `scalar_count`; no foreign-measure guard |
| F3, F5 | "đến hạn Quý III/2026", "quá hạn lâu nhất" → 20 arbitrary rows "khớp với yêu cầu" | `nhiem vu nao` → unfiltered `detail`; deadline/duration constraints ignored |
| S5, N1–N4 | "kèm kết quả", "vì sao", "Tổ công tác có ý kiến gì" → no text columns | the `detail` SELECT never includes `task_result`, `overdue_reason`, `task_force_comments`, `proposed_recommendation`, `next_plan` |
| S5 | 53 tasks in nhóm Đầu tư, shows 20, no disclosure | detail limit 20 (`detect_limit`) and a generic "Đã liệt kê N bản ghi khớp với yêu cầu" ([insight.py:1602](../ptsc-chat-data/backend/insight.py:1602)) |
| S1–S4 … | "nhóm top 27", invented causes, "phản ứng sớm khi xu hướng đảo chiều" on a single snapshot | generic ranking narrative ([insight.py:1683](../ptsc-chat-data/backend/insight.py:1683), :1761, :1777–1794) |
| M2b | "Vậy còn Ban Pháp chế thì sao?" after an overdue count → all 9 Pháp chế rows (answer is 0), **`cached: true` on both `/api/query` and `/api/query/stream`** | `SessionContextStore.get_followup_context` returns None for PMO: `_select_focus_dimension` only knows heavy `REGISTRY` entity columns ([conversation_context.py:264](../ptsc-chat-data/backend/conversation_context.py:264)). With no context, `run_pipeline` takes the cache path (`use_cache` requires `conversation_context is None`, [sql_engine.py](../ptsc-chat-data/backend/sql_engine.py) `run_pipeline`) and serves a context-free cached answer. `_apply_pmo_context_followup_to_fallback` itself is correct; it never gets the context. Redis store delegates to the same class, so prod is affected too. |
| (FE) | mechanical "công nợ quá hạn" would get PMO chips | `PMO_QUESTION_PATTERN` in [useChat.ts](../ptsc-chat-data/frontend/src/hooks/useChat.ts) runs for every template |
| (shared) | live mechanical routing may shift | `_detect_primary_dimension_intent` now returns None for **every** non-heavy template, mechanical included ([sql_engine.py](../ptsc-chat-data/backend/sql_engine.py), WIP diff) |

## File map

| File | Responsibility in this brief |
|---|---|
| `backend/planner.py` | `_pmo_heuristic_plan`: grain, giao-ban collapse, guards, new tags (`pmo_unit`, `pmo_progress`, `pmo_mismatch`, `pmo_content`), new shape `entity_summary`, detail limit |
| `backend/planner_sql_nonheavy.py` | `_pmo_task_tracking`: grain-aware counts/ratios, new WHERE clauses, detail content columns, `entity_summary` SQL |
| `backend/semantic.py` | count-alias labels (`so_hang_muc_*`, new qualifiers), labels for text columns |
| `backend/planner_intent.py` | three PMO entries in `UNSUPPORTED_MEASURE_LABELS` |
| `backend/pmo_narrative.py` (**new**) | scope sentence + PMO narrative (totals, ties, truncation, no generic filler) |
| `backend/routers/_query_pipeline.py` | call the PMO narrative; fast-path row cap for PMO |
| `backend/routers/query.py` | skip the dangling "so với" 409 for PMO-resolved questions; PMO wording |
| `backend/conversation_context.py` | keep PMO follow-up context |
| `backend/sql_engine.py` | narrow the WIP `_detect_primary_dimension_intent` gate to PMO |
| `templates/pmo_task_tracking/metrics.yml` | `total_tasks`, `overdue_ratio`, task-grain ratio formulas |
| `frontend/src/hooks/useChat.ts`, `frontend/src/AppShell.tsx` | chips gated by template |
| `tests/backend/test_pmo_task_tracking.py` (**new**) | all unit tests below (PMO has **zero** unit tests today) |

---

## Task 0 · Branch, baseline, cache namespace

**Files:** `backend/cache.py`

- [ ] **Step 1: move the WIP onto the feature branch** (the working tree comes along; nothing is lost)

```bash
cd /Users/zik/ORCA
git switch -c feature/pmo-task-tracking
git status --short
```

- [ ] **Step 2: bump the cache once for the whole branch.** In `backend/cache.py` set `CACHE_KEY_VERSION = "sql-v108-pmo-p0-task-grain"`.

- [ ] **Step 3: commit the WIP as-is**, so every P0 fix below is a reviewable diff on top of it

```bash
git add ptsc-chat-data/backend ptsc-chat-data/frontend/src ptsc-chat-data/templates/pmo_task_tracking \
  ptsc-chat-data/scripts/load_pmo_dataset.py ptsc-chat-data/scripts/poc_report_review.py \
  ptsc-chat-data/scripts/check_schema_sync.py ptsc-chat-data/tests ptsc-chat-data/docs/llm-surface-matrix.md
git reset -q ptsc-chat-data/backend/docs   # stray demo output, never commit
git status --short                         # confirm: no backend/docs, no demo-9q json, no .claude, no Trino JSON
git commit -m "feat(pmo): pmo_task_tracking template + deterministic path (WIP baseline before P0)"
```

- [ ] **Step 4: record the eval baseline** (BE running on :8010 with the default org on the PMO template, dataset loaded)

```bash
cd ptsc-chat-data && rm -rf .cache && python tests/eval/pmo_task_tracking_eval.py --json /tmp/pmo-baseline.json
```

Expected: `P0: 7/37 pass`, `P1: 0/12 pass`. Keep the file for the PR's before/after table.

---

## Task 1 · Task-grain counting (D1) + test scaffold

**Files:**
- Create: `tests/backend/test_pmo_task_tracking.py`
- Modify: `backend/planner.py` (`_pmo_heuristic_plan`, `_pmo_build_plan`)
- Modify: `backend/planner_sql_nonheavy.py` (`_pmo_count_alias`, `_pmo_task_tracking`, new helpers)
- Modify: `backend/semantic.py` (`_PMO_COUNT_ALIAS_PATTERN`, `_pmo_dynamic_count_label`, `FIELD_LABELS` block)
- Modify: `templates/pmo_task_tracking/metrics.yml`

**Interfaces produced (later tasks rely on these):**
- tag `pmo_unit=subtask` (absent ⇒ task grain)
- `_pmo_count_expr(tags) -> str`, `_pmo_count_if(condition, tags) -> str`, `_PMO_RATIO_CONDITIONS: dict[str, str]` in `planner_sql_nonheavy.py`
- count aliases: `so_luong_count` (tasks), `so_hang_muc_count` (subtasks), `so_nhiem_vu_<q…>_count`, `so_hang_muc_<q…>_count`

- [ ] **Step 1: create the test file with the fixture and the grain tests**

```python
"""pmo_task_tracking — planner + deterministic builder behaviour (CI-safe).

Synthetic fixture only: the real PTSC snapshot is customer data and is NOT
committed. Answer-level grading on the real snapshot lives in
tests/eval/pmo_task_tracking_eval.py (opt-in, needs a running backend)."""
from __future__ import annotations

import sqlite3
import sys
from pathlib import Path
from typing import Any

import pytest

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT / "backend"))

from planner import heuristic_plan  # noqa: E402
from planner_sql_nonheavy import build_nonheavy_deterministic_sql  # noqa: E402
from request_context import RequestContext, request_context_scope  # noqa: E402

TEMPLATE = "pmo_task_tracking"
ON_TRACK = "Đang triển khai (đúng tiến độ)"
BEHIND = "Đang triển khai (chậm tiến độ)"
STALLED = "Chưa có tiến triển so với kỳ trước"

# 3 tasks / 6 subtask rows. Every "nhiệm vụ" count must see 3, every
# "nhiệm vụ thành phần" count 6.
#   2026-001  Ban Công nghiệp        Trọng tâm     Nhân sự    3 subtasks, overdue, -01 stalled, -03 no status
#   2026-002  Ban Công nghiệp        Thường xuyên  Đầu tư     1 subtask, no status, no result
#   2026-003  Ban Tài chính Kế toán  Trọng tâm     Tài chính  2 subtasks, on track; board says "chậm" on -02
_T1 = {"task_code": "2026-001", "task_type_code": "TT", "task_type_name": "Trọng tâm", "task_group_name": "Nhân sự",
       "lead_department": "Ban Công nghiệp", "subtask_name": "Bổ sung nguồn lực", "is_overdue": 1,
       "due_date": "Quá hạn (30/6/2025)"}
_T2 = {"task_code": "2026-002", "task_type_code": "TX", "task_type_name": "Thường xuyên", "task_group_name": "Đầu tư",
       "lead_department": "Ban Công nghiệp", "subtask_name": "Kế hoạch đầu tư bến", "is_overdue": 0,
       "due_date": "Thường xuyên"}
_T3 = {"task_code": "2026-003", "task_type_code": "TT", "task_type_name": "Trọng tâm", "task_group_name": "Tài chính",
       "lead_department": "Ban Tài chính Kế toán", "subtask_name": "Tăng vốn điều lệ", "is_overdue": 0,
       "due_date": "Quý IV/2026", "task_result": "Đã trình HĐQT",
       "proposed_recommendation": "Đề nghị TCT phê duyệt phương án"}
_FIXTURE: list[dict[str, Any]] = [
    {**_T1, "subtask_code": "2026-001-01", "task_status": ON_TRACK, "task_force_status": ON_TRACK,
     "progress_status": STALLED, "task_result": "Đã tuyển 2/5 kỹ sư", "overdue_reason": "Thiếu ứng viên đạt yêu cầu",
     "execution_summary": "Đang phỏng vấn đợt 2", "next_plan": "Ngày 30/9/2026: hoàn thành tuyển dụng",
     "task_force_comments": "Đề nghị đẩy nhanh"},
    {**_T1, "subtask_code": "2026-001-02", "task_status": ON_TRACK, "task_force_status": ON_TRACK,
     "task_result": "Đã tuyển 1 kỹ sư"},
    {**_T1, "subtask_code": "2026-001-03", "task_result": "Chưa có ứng viên"},
    {**_T2, "subtask_code": "2026-002"},
    {**_T3, "subtask_code": "2026-003-01", "task_status": ON_TRACK, "task_force_status": ON_TRACK},
    {**_T3, "subtask_code": "2026-003-02", "task_status": ON_TRACK, "task_force_status": BEHIND},
]


@pytest.fixture()
def conn() -> sqlite3.Connection:
    db = sqlite3.connect(":memory:")
    db.executescript((ROOT / "templates" / TEMPLATE / "schema.sql").read_text(encoding="utf-8"))
    for row in _FIXTURE:
        cols = ", ".join(row)
        marks = ", ".join("?" for _ in row)
        db.execute(f"INSERT INTO fact_dtl_obt_task ({cols}) VALUES ({marks})", list(row.values()))
    return db


def _plan(question: str):
    with request_context_scope(RequestContext(org_id=TEMPLATE)):
        return heuristic_plan(question)


def _run(conn: sqlite3.Connection, question: str) -> list[dict[str, Any]]:
    with request_context_scope(RequestContext(org_id=TEMPLATE)):
        sql = build_nonheavy_deterministic_sql(heuristic_plan(question), None)
    assert sql, f"no deterministic SQL for {question!r}"
    cur = conn.execute(sql)
    names = [d[0] for d in cur.description]
    return [dict(zip(names, r)) for r in cur.fetchall()]


def _first_value(rows: list[dict[str, Any]]) -> Any:
    return next(iter(rows[0].values()))


def test_fixture_loads(conn: sqlite3.Connection) -> None:
    assert conn.execute("SELECT COUNT(*), COUNT(DISTINCT task_code) FROM fact_dtl_obt_task").fetchone() == (6, 3)


# --- Task 1: task grain (D1) -------------------------------------------------------

@pytest.mark.parametrize(("question", "expected"), [
    ("Có tổng cộng bao nhiêu nhiệm vụ?", 3),
    ("Có bao nhiêu nhiệm vụ thành phần?", 6),
    ("Có bao nhiêu nhiệm vụ trọng tâm?", 2),
    ("Có bao nhiêu nhiệm vụ đang quá hạn?", 1),
    ("Ban Công nghiệp có bao nhiêu nhiệm vụ?", 2),
    ("Ban Công nghiệp có bao nhiêu nhiệm vụ thành phần?", 4),
])
def test_counts_default_to_task_grain(conn: sqlite3.Connection, question: str, expected: int) -> None:
    assert _first_value(_run(conn, question)) == expected


def test_department_breakdown_counts_tasks_not_subtasks(conn: sqlite3.Connection) -> None:
    rows = _run(conn, "Mỗi ban chủ trì đang phụ trách bao nhiêu nhiệm vụ? Xếp từ nhiều đến ít.")
    assert {r["lead_department"]: r["so_luong_count"] for r in rows} == {
        "Ban Công nghiệp": 2, "Ban Tài chính Kế toán": 1,
    }


@pytest.mark.parametrize("question", [
    "Tỷ lệ nhiệm vụ trọng tâm trên tổng số nhiệm vụ là bao nhiêu?",
    "Tỷ lệ nhiệm vụ đã cập nhật kết quả thực hiện trong kỳ là bao nhiêu?",
])
def test_ratios_use_task_grain(conn: sqlite3.Connection, question: str) -> None:
    assert _first_value(_run(conn, question)) == pytest.approx(2 / 3, abs=1e-4)


def test_count_labels_name_the_grain() -> None:
    from semantic import field_label
    with request_context_scope(RequestContext(org_id=TEMPLATE)):
        assert field_label("so_hang_muc_count") == "số nhiệm vụ thành phần"
        assert field_label("so_hang_muc_qua_han_count") == "số nhiệm vụ thành phần quá hạn"
        assert field_label("so_nhiem_vu_qua_han_count") == "số nhiệm vụ quá hạn"
```

- [ ] **Step 2: run, confirm the grain tests fail**

Run: `pytest tests/backend/test_pmo_task_tracking.py -q`
Expected: `test_fixture_loads` passes; `test_counts_default_to_task_grain` fails on the task-grain rows (e.g. `6 != 3`), `test_department_breakdown…` fails (`4 != 2`), both ratio tests fail, `so_hang_muc_*` label asserts fail.

- [ ] **Step 3: planner — detect the grain.** In `_pmo_heuristic_plan`, right after `tags: list[str] = []`:

```python
    # Ban KHĐT counts two different things (sheet "Metrics list-NVTT"): "nhiệm vụ"
    # = one task_code, "nhiệm vụ thành phần" = one subtask row. Default to the task;
    # only an explicit component noun switches to the subtask grain.
    if re.search(r"thanh phan|hang muc|nhiem vu con|subtask", ntext):
        tags.append("pmo_unit=subtask")
```

In `_pmo_build_plan`, wherever `kpis` is `["total_subtasks"]`, use:

```python
        kpis = ["total_subtasks" if "pmo_unit=subtask" in tags else "total_tasks"]
```

- [ ] **Step 4: builder — grain-aware helpers.** In `planner_sql_nonheavy.py`, below `_PMO_DIMS`:

```python
def _pmo_is_subtask_grain(tags: dict[str, str]) -> bool:
    return tags.get("pmo_unit") == "subtask"


def _pmo_count_expr(tags: dict[str, str]) -> str:
    """COUNT for the requested grain: a task_code ("nhiệm vụ") by default, a subtask
    row ("nhiệm vụ thành phần") only when the question names it (decision D1)."""
    return "COUNT(*)" if _pmo_is_subtask_grain(tags) else "COUNT(DISTINCT t.task_code)"


def _pmo_count_if(condition: str, tags: dict[str, str]) -> str:
    """Grain-aware conditional count — the numerator of a PMO ratio."""
    if _pmo_is_subtask_grain(tags):
        return f"SUM(CASE WHEN {condition} THEN 1 ELSE 0 END)"
    return f"COUNT(DISTINCT CASE WHEN {condition} THEN t.task_code END)"


_PMO_RATIO_CONDITIONS: dict[str, str] = {
    "focus_task_ratio": "t.task_type_code = 'TT'",
    "reported_task_ratio": "t.task_result IS NOT NULL AND TRIM(t.task_result) <> ''",
}
```

Replace `_pmo_count_alias`:

```python
def _pmo_count_alias(tags: dict[str, str]) -> str:
    """A COUNT alias that encodes the grain and the active type/status/overdue filters
    (e.g. `so_nhiem_vu_qua_han_count`, `so_hang_muc_qua_han_count`) so the label —
    via semantic._pmo_dynamic_count_label — says exactly what was counted."""
    subtask = _pmo_is_subtask_grain(tags)
    parts = [
        _PMO_TYPE_ALIAS[tags["pmo_type"]] if tags.get("pmo_type") in _PMO_TYPE_ALIAS else None,
        _PMO_STATUS_ALIAS[tags["pmo_status"]] if tags.get("pmo_status") in _PMO_STATUS_ALIAS else None,
        "qua_han" if tags.get("pmo_overdue") == "1" else None,
    ]
    qualifiers = [p for p in parts if p]
    if not qualifiers:
        return "so_hang_muc_count" if subtask else "so_luong_count"
    base = "so_hang_muc" if subtask else "so_nhiem_vu"
    return f"{base}_" + "_".join(qualifiers) + "_count"
```

In `_pmo_task_tracking`, the `scalar_count` and `count_by_dim` branches become:

```python
    if shape == "scalar_count":
        return f"SELECT {_pmo_count_expr(tags)} AS {_pmo_count_alias(tags)} FROM fact_dtl_obt_task t{where_sql}"
```

```python
    if shape == "count_by_dim":
        dim = tags.get("pmo_dim", "lead_department")
        if dim not in _PMO_DIMS:
            dim = "lead_department"
        direction = "ASC" if tags.get("pmo_order") == "asc" else "DESC"
        count_alias = _pmo_count_alias(tags)
        return (
            f"SELECT t.{dim} AS {dim}, {_pmo_count_expr(tags)} AS {count_alias} "
            f"FROM fact_dtl_obt_task t{where_sql} "
            f"GROUP BY t.{dim} "
            f"ORDER BY {count_alias} {direction}, t.{dim} ASC LIMIT {limit}"
        )
```

(`distinct_count` already counts `DISTINCT` departments/groups, so leave it.) The two ratio shapes merge into one branch:

```python
    if shape in ("ratio", "ratio_by_dim"):
        metric = tags.get("pmo_metric")
        if metric not in _PMO_RATIO_CONDITIONS:
            metric = "reported_task_ratio" if shape == "ratio_by_dim" else "focus_task_ratio"
        num = _pmo_count_if(_PMO_RATIO_CONDITIONS[metric], tags)
        den = _pmo_count_expr(tags)
        den_alias = "so_hang_muc_count" if _pmo_is_subtask_grain(tags) else "so_luong_count"
        ratio_sql = f"ROUND({num} * 1.0 / NULLIF({den}, 0), 4) AS {metric}"
        if shape == "ratio":
            return f"SELECT {ratio_sql}, {den} AS {den_alias} FROM fact_dtl_obt_task t{where_sql}"
        dim = tags.get("pmo_dim", "lead_department")
        if dim not in _PMO_DIMS:
            dim = "lead_department"
        direction = "ASC" if tags.get("pmo_order") == "asc" else "DESC"
        return (
            f"SELECT t.{dim} AS {dim}, {ratio_sql}, {den} AS {den_alias} "
            f"FROM fact_dtl_obt_task t{where_sql} "
            f"GROUP BY t.{dim} "
            f"ORDER BY {metric} {direction}, t.{dim} ASC LIMIT {limit}"
        )
```

(Keep `ROUND(expr, n)` plain; `data_connector._adapt_sql` handles Postgres.)

- [ ] **Step 5: semantic labels.** In `semantic.py`: add `"so_hang_muc_count": "số nhiệm vụ thành phần",` next to `"so_luong_count"` in the PMO alias block, then generalize the parser:

```python
_PMO_COUNT_ALIAS_PATTERN = re.compile(r"^(so_nhiem_vu|so_hang_muc)_(.+)_count$")
_PMO_COUNT_BASE_LABELS = {"so_nhiem_vu": "số nhiệm vụ", "so_hang_muc": "số nhiệm vụ thành phần"}


def _pmo_dynamic_count_label(key: str) -> str | None:
  match = _PMO_COUNT_ALIAS_PATTERN.match(key)
  if not match:
    return None
  base_label = _PMO_COUNT_BASE_LABELS[match.group(1)]
  remaining = match.group(2)
  labels: list[str] = []
  for token in _PMO_COUNT_QUALIFIER_ORDER:
    if remaining == token:
      labels.append(_PMO_COUNT_QUALIFIER_LABELS[token])
      remaining = ""
      break
    prefix = f"{token}_"
    if remaining.startswith(prefix):
      labels.append(_PMO_COUNT_QUALIFIER_LABELS[token])
      remaining = remaining[len(prefix):]
  if remaining or not labels:
    return None  # unrecognized qualifier — don't guess, fall through to humanize
  return f"{base_label} " + " ".join(labels)
```

- [ ] **Step 6: metrics.yml.** Add a `total_tasks` metric (label `Tổng số nhiệm vụ`, expression `COUNT(DISTINCT t.task_code) FROM fact_dtl_obt_task t`, aliases `[số nhiệm vụ, tổng nhiệm vụ, số công việc, task count]`), relabel `total_subtasks` to `Tổng số nhiệm vụ thành phần` with aliases `[số nhiệm vụ thành phần, số hạng mục, số subtask]`, and switch `focus_task_ratio` / `reported_task_ratio` expressions to the task grain (`COUNT(DISTINCT CASE WHEN … THEN t.task_code END) * 1.0 / NULLIF(COUNT(DISTINCT t.task_code), 0)`). Fix the `overdue_count` description: it references a `delayed_count` metric that does not exist. Mirror the existing entries' fields exactly (`approval_status`, `version`, `last_reviewed: "2026-09-11"`, …).

- [ ] **Step 7: run.** `pytest tests/backend/test_pmo_task_tracking.py -q` → all pass. Then `pytest tests/backend -q` (no new failures) and `python scripts/check_schema_sync.py --all`.

- [ ] **Step 8: commit** `fix(pmo-p0-1): count tasks (task_code), not subtask rows, unless "thành phần" is asked`

---

## Task 2 · A named entity is a filter, never a breakdown ("giao ban", "nhóm công việc X", "ban chủ trì X")

**Files:** Modify `backend/planner.py` (`_pmo_heuristic_plan`) · Test: append to `tests/backend/test_pmo_task_tracking.py`

- [ ] **Step 1: failing tests**

```python
# --- Task 2: "giao ban" / "cho ban" --------------------------------------------------

@pytest.mark.parametrize("question", [
    "Tóm tắt tình hình thực hiện nhiệm vụ của Ban Tài chính Kế toán để báo cáo giao ban",
    "Các nhiệm vụ quá hạn của Ban Tài chính Kế toán cần đưa vào báo cáo giao ban tháng này",
    "Tóm tắt cho ban lãnh đạo các nhiệm vụ quá hạn của Ban Tài chính Kế toán",
])
def test_meeting_words_never_drop_the_named_department(question: str) -> None:
    rationale = _plan(question).rationale
    assert "pmo_dept=Ban Tài chính Kế toán" in rationale
    assert "pmo_shape=count_by_dim" not in rationale


def test_giao_ban_overdue_list_is_filtered(conn: sqlite3.Connection) -> None:
    rows = _run(conn, "Các nhiệm vụ quá hạn của Ban Công nghiệp cần đưa vào báo cáo giao ban tháng này")
    assert {r["task_code"] for r in rows} == {"2026-001"}


@pytest.mark.parametrize(("question", "expected"), [
    ("Nhóm công việc Đầu tư có bao nhiêu nhiệm vụ quá hạn?", 0),
    ("Nhóm công việc Nhân sự có bao nhiêu nhiệm vụ quá hạn?", 1),
    ("Ban chủ trì Ban Công nghiệp có bao nhiêu nhiệm vụ?", 2),
])
def test_dimension_noun_before_a_named_entity_is_a_filter(conn: sqlite3.Connection, question: str, expected: int) -> None:
    rows = _run(conn, question)
    assert len(rows) == 1, f"expected one value, got a {len(rows)}-row breakdown"
    assert _first_value(rows) == expected


def test_plural_dimension_cue_still_breaks_down() -> None:
    assert "pmo_shape=count_by_dim" in _plan("Mỗi nhóm công việc có bao nhiêu nhiệm vụ?").rationale
    assert "pmo_shape=count_by_dim" in _plan("Ban nào có nhiều nhiệm vụ quá hạn nhất?").rationale
```

- [ ] **Step 2: run** → the first test fails for all three phrasings (`pmo_shape=count_by_dim`, no `pmo_dept`); the dimension-noun test returns a multi-row breakdown.

- [ ] **Step 3: fix.** In `_pmo_heuristic_plan`, directly after `ntext = normalize_text(question)`:

```python
    # "giao ban" (the review meeting) is PMO's most common word and contains the token
    # "ban" (department). The bare "o ban" dim alternative matched inside "gia-o ban",
    # set dim=lead_department and DROPPED the named department's filter (golden F1/F2).
    # Collapse the meeting noun to one token before any dimension/entity matching.
    ntext = re.sub(r"\bgiao ban\b", "giaoban", ntext)
```

In the first dim regex, replace the alternative `o ban` with `\bo ban\b` (so "ch**o ban** lãnh đạo" no longer matches).

Then, right after the three `dim` regex blocks and the `depts`/`groups` matching (before the tags that depend on `dim`), a dimension noun that only *labels* the single named entity is not a breakdown:

```python
    # "Nhóm công việc Đầu tư …" / "Ban chủ trì Ban Công nghiệp …" name ONE entity of
    # that dimension — it's a filter, not a breakdown. Only a plural/interrogative cue
    # ("mỗi/từng/các/những/theo … / … nào") keeps the breakdown (golden F9).
    _PLURAL_CUE = r"\b(moi|tung|cac|nhung|theo)\s+(ban|don vi|phong|nhom)|\b(ban|don vi|phong|nhom)(\s+cong viec)?\s+nao\b|co cau|xep hang"
    if dim == "task_group_name" and len(groups) == 1 and not re.search(_PLURAL_CUE, ntext):
        dim = ""
    if dim == "lead_department" and len(depts) == 1 and not re.search(_PLURAL_CUE, ntext):
        dim = ""
```

- [ ] **Step 4: run** → pass (the third giao-ban phrasing fully passes once Task 3 adds `entity_summary`; until then it must at least carry `pmo_dept` and not be `count_by_dim`).
- [ ] **Step 5: commit** `fix(pmo-p0-2): a named department/group is a filter — "giao ban", "cho ban", "nhóm công việc X" no longer break down`

---

## Task 3 · New filters and shapes: overdue ratio, stalled progress, self-vs-board mismatch, entity summary

**Files:** Modify `backend/planner.py`, `backend/planner_sql_nonheavy.py`, `backend/semantic.py`, `templates/pmo_task_tracking/metrics.yml` · Test: append

**Interfaces produced:** tags `pmo_metric=overdue_ratio`, `pmo_progress=stalled`, `pmo_mismatch=1`; shape `entity_summary` (sets `pmo_dim`); alias qualifiers `chua_tien_trien`, `chua_cap_nhat`.

- [ ] **Step 1: failing tests**

```python
# --- Task 3: new filters / shapes --------------------------------------------------

def test_overdue_ratio_by_department_is_a_ratio(conn: sqlite3.Connection) -> None:
    rows = _run(conn, "Ban nào có tỷ lệ nhiệm vụ quá hạn cao nhất?")
    assert rows[0]["lead_department"] == "Ban Công nghiệp"
    assert rows[0]["overdue_ratio"] == pytest.approx(0.5)
    assert {r["lead_department"] for r in rows} == {"Ban Công nghiệp", "Ban Tài chính Kế toán"}


def test_stalled_progress_filter(conn: sqlite3.Connection) -> None:
    rows = _run(conn, "Nhiệm vụ nào chưa có tiến triển so với kỳ trước?")
    assert {r["task_code"] for r in rows} == {"2026-001"}


def test_self_report_vs_board_mismatch(conn: sqlite3.Connection) -> None:
    rows = _run(conn, "Nhiệm vụ nào đơn vị tự đánh giá đúng tiến độ nhưng Tổ công tác đánh giá khác?")
    assert {r["task_code"] for r in rows} == {"2026-003"}


def test_entity_summary_for_one_department(conn: sqlite3.Connection) -> None:
    rows = _run(conn, "Tóm tắt tình hình thực hiện nhiệm vụ của Ban Công nghiệp")
    assert rows == [{
        "lead_department": "Ban Công nghiệp",
        "so_luong_count": 2,
        "so_nhiem_vu_qua_han_count": 1,
        "so_nhiem_vu_dung_tien_do_count": 1,
        "so_nhiem_vu_chua_tien_trien_count": 1,
        "so_nhiem_vu_chua_cap_nhat_count": 2,
    }]


def test_new_qualifier_labels() -> None:
    from semantic import field_label
    with request_context_scope(RequestContext(org_id=TEMPLATE)):
        assert field_label("so_nhiem_vu_chua_tien_trien_count") == "số nhiệm vụ chưa có tiến triển"
        assert field_label("so_nhiem_vu_chua_cap_nhat_count") == "số nhiệm vụ chưa cập nhật trạng thái"
```

- [ ] **Step 2: run** → all five fail.

- [ ] **Step 3: planner.** In `_pmo_heuristic_plan`, after the status block:

```python
    if re.search(r"chua co tien trien|khong co tien trien|chua tien trien|khong tien trien", ntext):
        tags.append("pmo_progress=stalled")
    # Self-report (task_status) vs review board (task_force_status) — the comparison
    # the schema comment calls out. Keeps any "đúng tiến độ" status tag: that is the
    # self-report side of the comparison.
    if re.search(
        r"(to cong tac|\btct\b).{0,40}\b(khac|lech|khong khop|mau thuan)\b"
        r"|tu (danh gia|bao cao)\b.{0,60}\b(khac|lech|khong khop)\b",
        ntext,
    ):
        tags.append("pmo_mismatch=1")
```

Ratio detection. Replace the `_ratio_anchor` line and the `ratio_metric` line:

```python
    _ratio_anchor = bool(re.search(r"trong tam|bao cao|cap nhat ket qua|da co ket qua|qua han|tre han", ntext))
    ...
    if re.search(r"qua han|tre han", ntext):
        ratio_metric = "overdue_ratio"
    elif re.search(r"bao cao|cap nhat ket qua|da co ket qua", ntext):
        ratio_metric = "reported_task_ratio"
    else:
        ratio_metric = "focus_task_ratio"
```

Entity summary. Before the `if is_list:` shape cascade:

```python
    wants_summary = bool(re.search(r"tom tat|tinh hinh|tong quan", ntext)) and bool(depts or groups)
```

and insert as the second branch of the cascade (after `if is_list: shape = "detail"`):

```python
    elif wants_summary and not (is_count or is_ratio or dim):
        shape = "entity_summary"
        dim = "lead_department" if depts else "task_group_name"
```

In `_pmo_build_plan`, add the branch:

```python
    elif shape == "entity_summary":
        query_mode, detail_level, complexity = "generic", "summary", "low"
        dimensions = [dim]
        requested = [dim, "so_luong_count", "so_nhiem_vu_qua_han_count", "so_nhiem_vu_dung_tien_do_count",
                     "so_nhiem_vu_chua_tien_trien_count", "so_nhiem_vu_chua_cap_nhat_count"]
        kpis = ["total_tasks"]
```

and add `"entity_summary"` to `_PMO_ENTITY_SWAPPABLE_SHAPES`, so "Vậy còn Ban X thì sao?" after a summary swaps the entity.

- [ ] **Step 4: builder.** In `planner_sql_nonheavy.py`:

```python
_PMO_PROGRESS_STALLED_SQL = "t.progress_status LIKE 'Chưa có tiến triển%'"
_PMO_MISMATCH_SQL = (
    "t.task_status IS NOT NULL AND t.task_force_status IS NOT NULL "
    "AND t.task_force_status <> t.task_status"
)
_PMO_RATIO_CONDITIONS["overdue_ratio"] = "t.is_overdue = 1"
```

Give `_pmo_where` an `include_overdue: bool = True` parameter (guard the existing overdue clause with it) and append:

```python
    if tags.get("pmo_progress") == "stalled":
        clauses.append(_PMO_PROGRESS_STALLED_SQL)
    if tags.get("pmo_mismatch") == "1":
        clauses.append(_PMO_MISMATCH_SQL)
```

In `_pmo_task_tracking`, replace the `where = _pmo_where(...)` call. For a ratio, the numerator's own filter is excluded. For `overdue_ratio`, the type/status filters define the population and stay:

```python
    is_ratio_shape = shape in ("ratio", "ratio_by_dim")
    overdue_ratio = is_ratio_shape and tags.get("pmo_metric") == "overdue_ratio"
    where = _pmo_where(
        tags,
        include_type_status=(not is_ratio_shape) or overdue_ratio,
        include_overdue=not overdue_ratio,
    )
```

Add the shape:

```python
    if shape == "entity_summary":
        dim = tags.get("pmo_dim", "lead_department")
        if dim not in _PMO_DIMS:
            dim = "lead_department"
        return (
            f"SELECT t.{dim} AS {dim}, "
            "COUNT(DISTINCT t.task_code) AS so_luong_count, "
            "COUNT(DISTINCT CASE WHEN t.is_overdue = 1 THEN t.task_code END) AS so_nhiem_vu_qua_han_count, "
            f"COUNT(DISTINCT CASE WHEN {_PMO_STATUS_SQL['on_track']} THEN t.task_code END) AS so_nhiem_vu_dung_tien_do_count, "
            f"COUNT(DISTINCT CASE WHEN {_PMO_PROGRESS_STALLED_SQL} THEN t.task_code END) AS so_nhiem_vu_chua_tien_trien_count, "
            "COUNT(DISTINCT CASE WHEN t.task_status IS NULL THEN t.task_code END) AS so_nhiem_vu_chua_cap_nhat_count "
            f"FROM fact_dtl_obt_task t{where_sql} GROUP BY t.{dim} ORDER BY t.{dim}"
        )
```

- [ ] **Step 5: labels + metric.** In `semantic.py`, insert into `_PMO_COUNT_QUALIFIER_LABELS` **before** `"qua_han"` (order = parse order): `"chua_cap_nhat": "chưa cập nhật trạng thái", "chua_tien_trien": "chưa có tiến triển",`. In `metrics.yml` add `overdue_ratio` (label `Tỷ lệ nhiệm vụ quá hạn`, task-grain expression, tags `[pmo, task, overdue, ratio]`).
- [ ] **Step 6: run** → pass; full `pytest tests/backend -q`.
- [ ] **Step 7: commit** `feat(pmo-p0-3): overdue ratio, stalled-progress + self-vs-board filters, entity summary`

---

## Task 4 · Honest capability gap for what the snapshot cannot answer (D2) + PMO-aware "so với" gate

**Files:** Modify `backend/planner.py`, `backend/planner_intent.py` (`UNSUPPORTED_MEASURE_LABELS`), `backend/routers/query.py` · Test: append

The existing T2 honest-abstain path is reused unchanged: `QueryPlan(abstain=True, abstain_reason=…)` → `build_query_plan` returns early → `run_pipeline` → `_build_capability_gap_response` (message "Câu này cần {label} — workspace chưa có dữ liệu đó.").

- [ ] **Step 1: failing tests**

```python
# --- Task 4: honest capability gap ---------------------------------------------------

@pytest.mark.parametrize(("question", "reason"), [
    ("Doanh thu của PTSC Marine năm 2026 là bao nhiêu?", "pmo_foreign_measure"),
    ("Những nhiệm vụ nào đến hạn trong Quý III/2026?", "pmo_deadline"),
    ("Nhiệm vụ nào quá hạn lâu nhất?", "pmo_deadline"),
    ("Số nhiệm vụ quá hạn tháng này so với tháng trước thay đổi thế nào?", "pmo_single_snapshot"),
])
def test_unanswerable_constraints_abstain(question: str, reason: str) -> None:
    plan = _plan(question)
    assert plan.abstain is True
    assert plan.abstain_reason == reason


@pytest.mark.parametrize("question", [
    "Nhiệm vụ nào chưa có tiến triển so với kỳ trước?",
    "Những nhiệm vụ nào liên quan đến tiết kiệm chi phí?",
    "Có bao nhiêu nhiệm vụ đang quá hạn?",
])
def test_answerable_questions_do_not_abstain(question: str) -> None:
    assert not _plan(question).abstain


def test_abstain_labels_exist_and_stay_on_template() -> None:
    from planner_intent import unsupported_measure_label
    for reason in ("pmo_foreign_measure", "pmo_deadline", "pmo_single_snapshot"):
        label = unsupported_measure_label(reason)
        assert label != reason
        assert "OEE" not in label


def test_dangling_so_voi_gate_yields_to_pmo_planner() -> None:
    from routers.query import _metric_refinement_prompt, _pmo_plans_standalone
    with request_context_scope(RequestContext(org_id=TEMPLATE)):
        assert _pmo_plans_standalone("Nhiệm vụ nào chưa có tiến triển so với kỳ trước?")
        assert _pmo_plans_standalone("Số nhiệm vụ quá hạn tháng này so với tháng trước thay đổi thế nào?")
        assert "OEE" not in _metric_refinement_prompt()
    with request_context_scope(RequestContext(org_id="mechanical_manufacturing")):
        assert not _pmo_plans_standalone("So với tháng trước thì sao?")
        assert "OEE" in _metric_refinement_prompt()
```

- [ ] **Step 2: run** → all fail (no abstain; router helpers don't exist).

- [ ] **Step 3: planner guard.** Module level in `planner.py`, next to `_PMO_TASK_GROUPS`:

```python
# PMO snapshot limits (decision D2). A question naming a measure the PMO table does
# not have (and no task noun) is out of scope; deadline / duration questions need
# normalized due dates (P1); cross-period questions need >1 reporting snapshot.
# Answering any of these from the task table produced confident wrong answers
# (golden F3/F5/F12/F13: "Doanh thu PTSC Marine" → "17 nhiệm vụ").
_PMO_TASK_NOUN = re.compile(r"nhiem vu|cong viec|\bviec\b|hang muc|\btask")
_PMO_FOREIGN_MEASURE = re.compile(
    r"doanh thu|loi nhuan|chi phi|gia tri hop dong|ngan sach|dong tien|\boee\b|san luong|ton kho|cong no"
)
_PMO_DEADLINE_ASK = re.compile(r"den han|sap den han|han chot|truoc ngay|lau nhat|bao lau")
_PMO_TREND_ASK = re.compile(
    r"so voi (thang|ky|quy|nam|lan) (truoc|gan nhat)|xu huong|tang hay giam|tang giam|bien dong|qua cac (ky|thang|quy)"
)
_PMO_PROGRESS_STALLED = re.compile(r"chua co tien trien|khong co tien trien|chua tien trien|khong tien trien")


def _pmo_abstain_reason(ntext: str) -> str | None:
    if _PMO_FOREIGN_MEASURE.search(ntext) and not _PMO_TASK_NOUN.search(ntext):
        return "pmo_foreign_measure"
    # "chưa có tiến triển so với kỳ trước" is a progress_status VALUE, not a trend ask.
    if _PMO_TREND_ASK.search(ntext) and not _PMO_PROGRESS_STALLED.search(ntext):
        return "pmo_single_snapshot"
    if _PMO_DEADLINE_ASK.search(ntext):
        return "pmo_deadline"
    return None
```

Reuse `_PMO_PROGRESS_STALLED` in Task 3's progress detection instead of the inline regex. At the top of `_pmo_heuristic_plan`, after the giao-ban collapse:

```python
    abstain_reason = _pmo_abstain_reason(ntext)
    if abstain_reason:
        return QueryPlan(
            intent="generic",
            query_mode="generic",
            strategy="deterministic",
            complexity="low",
            detail_level="summary",
            abstain=True,
            abstain_reason=abstain_reason,
            rationale=f"heuristic-planner|pmo-abstain:{abstain_reason}",
        )
```

- [ ] **Step 4: labels.** In `planner_intent.py`, `UNSUPPORTED_MEASURE_LABELS` add (additive; keys only PMO emits):

```python
    "pmo_foreign_measure": "dữ liệu tài chính/sản xuất (workspace này chỉ có dữ liệu theo dõi nhiệm vụ)",
    "pmo_deadline": "mốc thời hạn đã chuẩn hóa (cột thời hạn hiện là văn bản tự do)",
    "pmo_single_snapshot": "dữ liệu nhiều kỳ báo cáo (hiện mới có 1 kỳ)",
```

- [ ] **Step 5: router.** In `routers/query.py`, below `_METRIC_REFINEMENT_CLARIFICATION_PROMPT`:

```python
_METRIC_REFINEMENT_CLARIFICATION_PROMPTS: dict[str, str] = {
    "pmo_task_tracking": "Bạn muốn so sánh chỉ số nào? (ví dụ: số nhiệm vụ quá hạn, tỷ lệ cập nhật kết quả)",
}


def _metric_refinement_prompt() -> str:
    return _METRIC_REFINEMENT_CLARIFICATION_PROMPTS.get(
        get_current_org_template(), _METRIC_REFINEMENT_CLARIFICATION_PROMPT
    )


def _pmo_plans_standalone(question: str) -> bool:
    """A question the deterministic PMO planner fully resolves — including an honest
    abstain — is a complete first question, not a dangling "so với …?" refinement
    (e.g. "chưa có tiến triển so với kỳ trước" is a progress_status filter)."""
    if get_current_org_template() != "pmo_task_tracking":
        return False
    from planner import _pmo_heuristic_plan
    return _pmo_heuristic_plan(question) is not None
```

(`from metric_registry import get_current_org_template` at the top if it isn't imported there yet.) At **both** call sites (`/api/query` ≈ line 796 and `/api/query/stream` ≈ line 1402):

```python
        if not _pmo_plans_standalone(req.question) and _is_empty_session_refinement(
            req.question, followup_context, _main.session_context_store, req.session_id
        ):
            raise HTTPException(status_code=409, detail=_metric_refinement_prompt())
```

(and the SSE variant with `_public_error_payload(409, _metric_refinement_prompt())`). Confirm the request context (template) is already set at that point in the handler; if not, resolve the template from `access_context` as the handler does elsewhere.

- [ ] **Step 6: run** → pass. **Step 7: commit** `fix(pmo-p0-4): honest capability gap for deadline/trend/foreign-measure; PMO-aware "so với" gate`

---

## Task 5 · Detail answers show the text the question asks for, and the whole filtered list

**Files:** Modify `backend/planner.py`, `backend/planner_sql_nonheavy.py`, `backend/semantic.py`, `backend/routers/_query_pipeline.py` · Test: append

**Interfaces produced:** tag `pmo_content=<c1~c2…>` with `c ∈ {result, reason, comments, recommendation, plan}`; detail limit 100.

- [ ] **Step 1: failing tests**

```python
# --- Task 5: detail content + limit --------------------------------------------------

def test_result_question_shows_result_columns(conn: sqlite3.Connection) -> None:
    rows = _run(conn, "Liệt kê các nhiệm vụ thuộc nhóm Đầu tư kèm trạng thái và kết quả mới nhất.")
    assert {"task_status", "task_result", "due_date"} <= set(rows[0])
    assert {r["task_code"] for r in rows} == {"2026-002"}


@pytest.mark.parametrize(("question", "columns", "codes"), [
    ("Vì sao các nhiệm vụ của Ban Công nghiệp bị quá hạn?", {"overdue_reason", "execution_summary"}, {"2026-001"}),
    ("Tổ công tác có ý kiến gì về nhiệm vụ của Ban Công nghiệp?", {"task_force_comments"}, {"2026-001"}),
    ("Những nhiệm vụ nào đang có kiến nghị, đề xuất cần lãnh đạo cho ý kiến?", {"proposed_recommendation"}, {"2026-003"}),
    ("Kế hoạch tiếp theo của các nhiệm vụ trọng tâm Ban Công nghiệp là gì?", {"next_plan"}, {"2026-001"}),
])
def test_content_questions_show_their_text(conn: sqlite3.Connection, question: str, columns: set[str], codes: set[str]) -> None:
    rows = _run(conn, question)
    assert columns <= set(rows[0])
    assert {r["task_code"] for r in rows} == codes


def test_detail_shows_the_full_filtered_list_unless_a_number_is_asked() -> None:
    assert _plan("Liệt kê các nhiệm vụ thuộc nhóm Đầu tư").limit == 100
    assert _plan("Liệt kê top 5 nhiệm vụ quá hạn").limit == 5
```

- [ ] **Step 2: run** → fail.

- [ ] **Step 3: planner.** After the mismatch block in `_pmo_heuristic_plan`:

```python
    # Which free-text columns the answer must show (Khung báo cáo giao ban fields).
    # "cho ý kiến" alone ("… cần lãnh đạo cho ý kiến") is NOT a Tổ công tác comment ask.
    content: list[str] = []
    if re.search(r"ket qua", ntext):
        content.append("result")
    if re.search(r"vi sao|tai sao|nguyen nhan|ly do", ntext):
        content.append("reason")
    if re.search(r"y kien|nhan xet|gop y", ntext) and re.search(r"to cong tac|\btct\b", ntext):
        content.append("comments")
    if re.search(r"kien nghi|de xuat|de nghi", ntext):
        content.append("recommendation")
    if re.search(r"ke hoach tiep theo|ke hoach tiep|buoc tiep theo", ntext):
        content.append("plan")
    if content:
        tags.append("pmo_content=" + "~".join(content))
```

Shape cascade: change the first branch to `if is_list or (content and not (is_count or is_ratio)):` → `shape = "detail"`.

Detail limit, next to `_pmo_breakdown_limit`:

```python
# The dispatcher clamps every non-heavy LIMIT to 100 (build_nonheavy_deterministic_sql).
_PMO_DETAIL_MAX_ROWS = 100
_PMO_DETAIL_EXPLICIT_LIMIT = re.compile(r"top\s*\d+|\blay\s*\d+|\d+\s*(nhiem vu|viec|hang muc)\b")


def _pmo_detail_limit(question: str) -> int:
    """A filtered PMO list is small (one department ≤ 28 rows); show all of it unless
    the question asks for N. Truncation beyond 100 is disclosed by pmo_narrative."""
    if _PMO_DETAIL_EXPLICIT_LIMIT.search(normalize_text(question)):
        return detect_limit(question)
    return _PMO_DETAIL_MAX_ROWS
```

and in `_pmo_build_plan`: `effective_limit = _pmo_breakdown_limit(question) if shape in ("count_by_dim", "ratio_by_dim") else _pmo_detail_limit(question) if shape == "detail" else detect_limit(question)`.

- [ ] **Step 4: builder.** In `planner_sql_nonheavy.py`:

```python
_PMO_CONTENT_COLUMNS: dict[str, tuple[str, ...]] = {
    "result": ("task_result", "next_plan"),
    "reason": ("overdue_reason", "execution_summary"),
    "comments": ("task_force_comments",),
    "recommendation": ("proposed_recommendation",),
    "plan": ("next_plan",),
}
# "Có ý kiến / có kiến nghị gì?" → only rows that have one. Result/reason/plan keep
# every row: an empty cell there IS the answer ("chưa báo cáo").
_PMO_CONTENT_NONEMPTY_FILTER: dict[str, str] = {
    "comments": "t.task_force_comments IS NOT NULL AND TRIM(t.task_force_comments) <> ''",
    "recommendation": "t.proposed_recommendation IS NOT NULL AND TRIM(t.proposed_recommendation) <> ''",
}


def _pmo_content(tags: dict[str, str]) -> list[str]:
    return [c for c in tags.get("pmo_content", "").split("~") if c in _PMO_CONTENT_COLUMNS]
```

In `_pmo_where`, append `clauses.append(_PMO_CONTENT_NONEMPTY_FILTER[c])` for each `c in _pmo_content(tags)` that has an entry. Replace the `detail` branch:

```python
    if shape == "detail":
        content_cols: list[str] = []
        for c in _pmo_content(tags):
            for col in _PMO_CONTENT_COLUMNS[c]:
                if col not in content_cols:
                    content_cols.append(col)
        # subtask_code first: a task fans out into several same-named subtask rows.
        select = ["t.subtask_code", "t.task_code", "t.subtask_name", "t.lead_department"]
        if not content_cols:
            select += ["t.task_group_name", "t.task_type_name"]
        select += [
            "t.task_status",
            "t.due_date",
            "CASE WHEN t.is_overdue = 1 THEN 'Quá hạn' ELSE 'Chưa quá hạn' END AS tinh_trang_han",
        ]
        select += [f"t.{c}" for c in content_cols]
        return (
            f"SELECT {', '.join(select)} FROM fact_dtl_obt_task t{where_sql} "
            f"ORDER BY t.is_overdue DESC, t.lead_department, t.task_code, t.subtask_code LIMIT {limit}"
        )
```

("Chưa quá hạn", not "Trong hạn": 40 rows carry "Đóng" / "Thường xuyên" in `due_date`, so "trong hạn" was an inference.)

- [ ] **Step 5: labels.** Add to `_TEMPLATE_FIELD_LABEL_OVERRIDES["pmo_task_tracking"]` in `semantic.py`: `"task_result": "kết quả thực hiện"`, `"next_plan": "kế hoạch tiếp theo"`, `"overdue_reason": "lý do quá hạn"`, `"execution_summary": "tóm lược thực hiện"`, `"task_force_comments": "ý kiến Tổ công tác"`, `"proposed_recommendation": "đề xuất, kiến nghị"`.

- [ ] **Step 6: fast path.** In `routers/_query_pipeline.py` `_resolve_postprocess_results`, the existing PMO branch raises `fast_postprocess_max_rows` to 50. Make it 100 and extend the comment: a 100-row PMO list must stay on the deterministic narrative (Task 6), not go to the LLM.

- [ ] **Step 7: run** → pass. **Step 8: commit** `feat(pmo-p0-5): detail answers show the asked-for text columns and the full filtered list`

---

## Task 6 · PMO narrative: scope first, totals, ties, truncation, no generic filler (D3)

**Files:** Create `backend/pmo_narrative.py` · Modify `backend/routers/_query_pipeline.py` · Test: append

- [ ] **Step 1: failing tests**

```python
# --- Task 6: narrative ----------------------------------------------------------------

def _generic_insight():
    from schemas import InsightResponse
    return InsightResponse(
        summary="Kết quả hiện cho thấy Ban A đang dẫn đầu. Khoảng cách giữa vị trí đầu và cuối trong nhóm top 3 là 5.",
        trends=["Ban A chiếm 43.8% tổng của nhóm top."],
        anomalies=[],
        causes=["Chênh lệch phản ánh phạm vi công việc được giao."],
        actions=[],
        confidence=0.8,
        data_sources=["fact_dtl_obt_task"],
    )


def test_ranking_narrative_states_total_and_ties_without_filler() -> None:
    from pmo_narrative import pmo_postprocess_insight
    rows = [
        {"lead_department": "Ban A", "so_nhiem_vu_qua_han_count": 7},
        {"lead_department": "Ban B", "so_nhiem_vu_qua_han_count": 7},
        {"lead_department": "Ban C", "so_nhiem_vu_qua_han_count": 2},
    ]
    planner = {"limit": 50, "rationale": "heuristic-planner|pmo_shape=count_by_dim|pmo_overdue=1|pmo_dim=lead_department|pmo_order=desc"}
    with request_context_scope(RequestContext(org_id=TEMPLATE)):
        out = pmo_postprocess_insight(_generic_insight(), rows=rows, columns=list(rows[0]), planner=planner)
    assert out.summary.startswith("Phạm vi: quá hạn.")
    assert "Tổng cộng 16 nhiệm vụ quá hạn" in out.summary
    assert "Ban A và Ban B cùng cao nhất với 7" in out.summary
    assert "nhóm top" not in out.summary + " ".join(out.trends)
    assert out.causes == [] and out.actions == []


def test_detail_narrative_counts_tasks_and_discloses_truncation() -> None:
    from pmo_narrative import pmo_postprocess_insight
    rows = [{"task_code": "2026-001", "subtask_code": f"2026-001-0{i}"} for i in (1, 2)]
    rows.append({"task_code": "2026-002", "subtask_code": "2026-002"})
    rationale = "heuristic-planner|pmo_shape=detail|pmo_dept=Ban Công nghiệp|pmo_order=desc"
    with request_context_scope(RequestContext(org_id=TEMPLATE)):
        full = pmo_postprocess_insight(_generic_insight(), rows=rows, columns=list(rows[0]),
                                       planner={"limit": 100, "rationale": rationale})
        cut = pmo_postprocess_insight(_generic_insight(), rows=rows, columns=list(rows[0]),
                                      planner={"limit": 3, "rationale": rationale})
    assert full.summary.startswith("Phạm vi: Ban Công nghiệp.")
    assert "3 nhiệm vụ thành phần thuộc 2 nhiệm vụ" in full.summary
    assert "Đang hiển thị 3 dòng đầu tiên" in cut.summary


def test_scope_sentence_flags_an_unfiltered_answer() -> None:
    from pmo_narrative import scope_sentence
    assert "chưa áp dụng điều kiện lọc" in scope_sentence({"pmo_shape": "detail"})
```

- [ ] **Step 2: run** → `ModuleNotFoundError: pmo_narrative`.

- [ ] **Step 3: create `backend/pmo_narrative.py`**

```python
"""pmo_task_tracking answer narrative — deterministic, scope-first.

Replaces the generic ranking/list narrative for PMO answers: states the applied
scope ("Phạm vi: …") so a mis-parsed filter is visible instead of silent, states
totals, handles ties, discloses truncation, and never adds template-generic
causes/actions (PMO rows carry no evidence for a cause). Scalar/ratio/summary
answers keep their existing sentence, prefixed with the scope."""
from __future__ import annotations

import re
from typing import Any

from schemas import InsightResponse
from semantic import field_labels

_STATUS_LABELS = {
    "on_track": "đúng tiến độ", "behind": "chậm tiến độ", "done": "hoàn thành",
    "not_started": "chưa thực hiện", "blocked": "vướng mắc/cần hỗ trợ",
}
_TYPE_LABELS = {"TT": "nhiệm vụ trọng tâm", "TX": "nhiệm vụ thường xuyên"}
_CONTENT_SCOPE = {"comments": "có ý kiến Tổ công tác", "recommendation": "có đề xuất, kiến nghị"}


def pmo_tags(rationale: str) -> dict[str, str]:
    out: dict[str, str] = {}
    for part in str(rationale or "").split("|"):
        if part.startswith("pmo_") and "=" in part:
            key, _, value = part.partition("=")
            out[key] = value
    return out


def scope_sentence(tags: dict[str, str]) -> str:
    parts: list[str] = []
    if tags.get("pmo_depts"):
        parts.append(", ".join(tags["pmo_depts"].split("~")))
    elif tags.get("pmo_dept"):
        parts.append(tags["pmo_dept"])
    if tags.get("pmo_group"):
        parts.append(f"nhóm {tags['pmo_group']}")
    if tags.get("pmo_type") in _TYPE_LABELS:
        parts.append(_TYPE_LABELS[tags["pmo_type"]])
    if tags.get("pmo_status") in _STATUS_LABELS:
        parts.append(f"trạng thái {_STATUS_LABELS[tags['pmo_status']]}")
    if tags.get("pmo_overdue") == "1" and tags.get("pmo_metric") != "overdue_ratio":
        parts.append("quá hạn")
    if tags.get("pmo_progress") == "stalled":
        parts.append("chưa có tiến triển so với kỳ trước")
    if tags.get("pmo_mismatch") == "1":
        parts.append("đơn vị tự đánh giá khác Tổ công tác")
    for content in tags.get("pmo_content", "").split("~"):
        if content in _CONTENT_SCOPE:
            parts.append(_CONTENT_SCOPE[content])
    if not parts:
        return "Phạm vi: toàn bộ nhiệm vụ (chưa áp dụng điều kiện lọc nào)."
    return "Phạm vi: " + " · ".join(parts) + "."


def _noun(label: str) -> str:
    return re.sub(r"^số (lượng )?", "", label.strip().lower()) or label


def _fmt(value: Any) -> str:
    if isinstance(value, float) and value <= 1:
        return f"{value * 100:.1f}%".replace(".", ",")
    if isinstance(value, (int, float)):
        return f"{int(value):,}".replace(",", ".")
    return str(value)


def pmo_postprocess_insight(
    insight: InsightResponse,
    *,
    rows: list[dict[str, Any]],
    columns: list[str],
    planner: dict[str, Any],
) -> InsightResponse:
    tags = pmo_tags(str(planner.get("rationale") or ""))
    shape = tags.get("pmo_shape")
    if not shape:
        return insight
    limit = int(planner.get("limit") or 0)
    truncated = bool(limit) and len(rows) >= limit
    labels = field_labels(columns)
    summary = insight.summary
    trends = list(insight.trends or [])

    if shape == "detail":
        trends = []
        n_tasks = len({r.get("task_code") for r in rows if r.get("task_code")})
        if not rows:
            summary = "Không có nhiệm vụ nào khớp điều kiện."
        elif truncated:
            summary = (
                f"Đang hiển thị {len(rows)} dòng đầu tiên — kết quả thực tế nhiều hơn. "
                "Hãy lọc thêm theo ban, nhóm công việc hoặc loại nhiệm vụ."
            )
        else:
            summary = f"Có {len(rows)} nhiệm vụ thành phần thuộc {n_tasks} nhiệm vụ."
    elif shape in ("count_by_dim", "ratio_by_dim") and rows:
        dim_col = next((c for c in columns if isinstance(rows[0].get(c), str)), None)
        val_col = next(
            (c for c in columns if c != dim_col and isinstance(rows[0].get(c), (int, float))), None
        )
        if dim_col and val_col:
            trends = []
            values = [r[val_col] for r in rows if isinstance(r.get(val_col), (int, float))]
            ascending = tags.get("pmo_order") == "asc"
            best = min(values) if ascending else max(values)
            leaders = [str(r.get(dim_col)) for r in rows if r.get(val_col) == best]
            head = " và ".join(leaders[:3]) + (" (và các đơn vị khác)" if len(leaders) > 3 else "")
            rank = "thấp nhất" if ascending else "cao nhất"
            sentences: list[str] = []
            if shape == "count_by_dim" and not truncated:
                sentences.append(
                    f"Tổng cộng {_fmt(sum(values))} {_noun(labels.get(val_col, val_col))} "
                    f"trên {len(rows)} {labels.get(dim_col, dim_col).lower()}."
                )
            sentences.append(f"{head} {'cùng ' if len(leaders) > 1 else ''}{rank} với {_fmt(best)}.")
            summary = " ".join(sentences)

    return InsightResponse(**{
        **insight.model_dump(),
        "summary": f"{scope_sentence(tags)} {summary}".strip(),
        "trends": trends,
        "causes": [],
        "actions": [],
    })
```

- [ ] **Step 4: wire it.** In `routers/_query_pipeline.py` `_resolve_postprocess_results`, next to `_patch_strategy_confidence`:

```python
    def _pmo_finalize(candidate: InsightResponse) -> InsightResponse:
        try:
            from metric_registry import get_current_org_template
            if get_current_org_template() != "pmo_task_tracking":
                return candidate
            from pmo_narrative import pmo_postprocess_insight
            return pmo_postprocess_insight(candidate, rows=rows, columns=columns, planner=planner_payload)
        except Exception:
            logger.exception("pmo narrative failed; fail-open (generic insight kept)")
            return candidate
```

Apply it at **both** returns: `return _pmo_finalize(_patch_strategy_confidence(fallback_insight)), fallback_charts` on the fast path, and `insight = _pmo_finalize(_patch_strategy_confidence(insight))` on the slow path.

- [ ] **Step 5: run** → pass. **Step 6: commit** `feat(pmo-p0-6): scope-first PMO narrative — totals, ties, truncation, no generic causes`

---

## Task 7 · Follow-up context is dropped for PMO → context-free cached answer

**Files:** Modify `backend/conversation_context.py` (`SessionContextStore.get_followup_context`) · Test: append

Reproduced on both endpoints: "Ban Thương mại có bao nhiêu nhiệm vụ quá hạn?" then "Vậy còn Ban Pháp chế thì sao?" gives `cached: true` and 9 Pháp chế rows. The correct answer is 0 overdue.

- [ ] **Step 1: failing tests**

```python
# --- Task 7: follow-up context --------------------------------------------------------

_PREV_OVERDUE_TM = "heuristic-planner|pmo_shape=scalar_count|pmo_dept=Ban Thương mại|pmo_overdue=1|pmo_order=desc"


@pytest.mark.parametrize(("columns", "rows"), [
    (["so_nhiem_vu_qua_han_count"], [{"so_nhiem_vu_qua_han_count": 1}]),
    (["lead_department", "so_nhiem_vu_qua_han_count"],
     [{"lead_department": "Ban Thương mại", "so_nhiem_vu_qua_han_count": 1}]),
])
def test_followup_context_survives_a_pmo_turn(columns: list[str], rows: list[dict[str, Any]]) -> None:
    from conversation_store import build_conversation_state_store
    from planner_sql import build_followup_where_clause
    store = build_conversation_state_store(store_type="in_memory", session_ttl_seconds=600)
    planner = {"rationale": _PREV_OVERDUE_TM, "strategy": "deterministic", "detail_level": "summary"}
    with request_context_scope(RequestContext(org_id=TEMPLATE)):
        store.record_turn("s1", "Ban Thương mại có bao nhiêu nhiệm vụ quá hạn?", "SELECT 1", columns, rows,
                          planner=planner)
        ctx = store.get_followup_context("s1", "Vậy còn Ban Pháp chế thì sao?")
    assert ctx is not None, "PMO follow-up context dropped → run_pipeline serves a context-free cached answer"
    assert ctx["previous_planner"]["rationale"] == _PREV_OVERDUE_TM
    # No focus scope: the entity swap is done by the PMO planner, never by an IN-filter
    # on the previous department (that would AND two departments → always 0 rows).
    assert build_followup_where_clause(ctx, {"lead_department": "t.lead_department"}) is None


def test_bare_entity_followup_keeps_previous_filters(conn: sqlite3.Connection) -> None:
    from planner import _apply_pmo_context_followup_to_fallback
    ctx = {"previous_planner": {"rationale": _PREV_OVERDUE_TM.replace("Ban Thương mại", "Ban Tài chính Kế toán")}}
    question = "Vậy còn Ban Công nghiệp thì sao?"
    with request_context_scope(RequestContext(org_id=TEMPLATE)):
        plan = _apply_pmo_context_followup_to_fallback(question, heuristic_plan(question), ctx)
        sql = build_nonheavy_deterministic_sql(plan, ctx)
    assert "pmo_overdue=1" in plan.rationale
    assert conn.execute(sql).fetchone()[0] == 1
```

- [ ] **Step 2: run** → `test_followup_context_survives_a_pmo_turn` fails (`ctx is None`) for both parametrizations. The second test should already pass: a regression guard for the part that works.

- [ ] **Step 3: fix.** In `get_followup_context`, the branch `if not resolved_reference:` → `if not focus_dimension: return None`. Replace that `return None` with:

```python
            if not focus_dimension:
                # pmo_task_tracking answers carry their filters in the planner
                # rationale (pmo_*=… tags) and their dimension columns
                # (lead_department / task_group_name) are not REGISTRY entities, so
                # there is never a focus dimension here. Returning None made
                # run_pipeline treat the follow-up as a fresh question and serve a
                # context-free CACHED answer (golden M2b). Hand back the previous plan
                # with an empty scope; _apply_pmo_context_followup_to_fallback swaps
                # the entity. Only PMO plans carry "pmo_shape=", so no other template
                # is affected.
                previous_rationale = str((latest.get("planner") or {}).get("rationale") or "")
                if "pmo_shape=" in previous_rationale:
                    return {
                        "previous_question": latest.get("question", ""),
                        "previous_sql": latest.get("sql", ""),
                        "previous_columns": list(latest.get("columns", []) or []),
                        "previous_planner": latest.get("planner") or {},
                        "dataset_version": latest.get("dataset_version", ""),
                        "focus_dimension": "",
                        "focus_values": [],
                        "scope_size": 0,
                        "enforce_scope": False,
                        "ambiguity": ambiguity_info,
                        "current_focus": current_focus,
                        "root_anchor": root_anchor,
                        "scope_stack": list(self._scope_stack.get(session_id, [])),
                    }
                return None
```

The Redis store delegates to this class, so prod is covered by the same fix. If `build_followup_where_clause` still emits a clause for this dict, make it return None when `focus_values` is empty (and add a mechanical/heavy regression test for that change, since it's shared).

- [ ] **Step 4: run** → pass. Also run the conversation-context tests: `pytest tests/backend -q -k "conversation or followup or session"`.
- [ ] **Step 5: end-to-end check on the live BE** (restart; `rm -rf .cache`): ask the two turns in one session on `/api/query/stream`. Expect turn 2 `cached: false`, rationale `…pmo-context-followup`, value 0.
- [ ] **Step 6: commit** `fix(pmo-p0-7): keep follow-up context for PMO turns (no context-free cache hit)`

---

## Task 8 · FE follow-up chips gated by the workspace template

**Files:** Modify `frontend/src/hooks/useChat.ts`, `frontend/src/AppShell.tsx` · Test: `frontend/src/hooks/useChat.test.ts`

- [ ] **Step 1: failing test** (append inside `describe('buildContextualSuggestions', …)`)

```ts
  it('uses PMO follow-ups only inside a PMO workspace', () => {
    const pmo = buildContextualSuggestions('Ban nào đang trễ nhiều nhất?', ['A', 'B', 'C'], 'pmo_task_tracking');
    expect(pmo.join(' ')).toContain('nhiệm vụ');
    const mech = buildContextualSuggestions('Khách hàng nào đang có công nợ quá hạn trên 60 ngày?', ['A', 'B', 'C'], 'mechanical_manufacturing');
    expect(mech.join(' ')).not.toContain('nhiệm vụ');
  });
```

- [ ] **Step 2: run** `cd frontend && npx vitest run src/hooks/useChat.test.ts` → the mechanical assertion fails: "công nợ quá hạn" matches the ungated `PMO_QUESTION_PATTERN`.

- [ ] **Step 3: fix.**
  - `buildContextualSuggestions(question: string, baseSuggestions: string[], templateSlug?: string)`; replace `if (PMO_QUESTION_PATTERN.test(trimmedQuestion))` with `if (templateSlug === 'pmo_task_tracking')`, and delete `PMO_QUESTION_PATTERN` together with its comment.
  - **Revert** the WIP change to the final fallback at the end of `buildContextualSuggestions` back to the original three heavy suggestions. PMO now always returns earlier, so that line only affects the other templates, and their prod behaviour must not change in this branch.
  - `interface UseChatOptions { …; templateSlug?: string; }`; in `useChat`, `const templateSlug = options.templateSlug;` and the effect becomes `setSuggestions(sanitizeSuggestionList(buildContextualSuggestions(lastUserQuestion, baseSuggestions, templateSlug), DEFAULT_SUGGESTIONS));` with deps `[lastUserQuestion, baseSuggestions, templateSlug]`.
  - `AppShell.tsx`: `useChat({ personaStorageKey, seedSuggestions: starterCards.map((c) => c.text), templateSlug: workspaceOrg?.industry })`.
  - Keep the `MEANINGFUL_SUGGESTION_PATTERN` additions (they only widen what counts as a meaningful chip).

- [ ] **Step 4: run** `npm run test:run && npm run build` → pass. **Step 5: commit** `fix(pmo-p0-8): PMO follow-up chips only in PMO workspaces`

---

## Task 9 · Shared-change audit of the WIP (mechanical pilot is live)

Your report says only two changes touch other templates. The diff has more. For each item below: **narrow it to PMO**, or **keep it** with a test on heavy **and** mechanical and a line in the PR's "Shared changes" section.

| # | Change (WIP) | Affects | Required action |
|---|---|---|---|
| 1 | `sql_engine._detect_primary_dimension_intent` returns None when `template != "heavy_industry"` | **all non-heavy, incl. live mechanical** (feeds `heuristic_plan(primary_intent=…)`, `_sql_matches_intent`, cache meta) | **Narrow to `== "pmo_task_tracking"`** in this branch. Widening to other templates is a separate go. |
| 2 | `_query_pipeline._patch_strategy_confidence` now also runs on the fast path | all templates: "Cần kiểm tra" badge disappears on deterministic answers | Keep (it's a real fix), add a mechanical test asserting the patched confidence, and list it in the PR. |
| 3 | `insight` chart description: categorical-bar branch + sentence-casing; `test_insight_labels.py` assertions loosened to `.lower()` | all templates' chart descriptions | Keep, add one heavy and one mechanical assertion on the new wording, list it in the PR. |
| 4 | `planner_intent.is_ascending_rank_question` accepts "ít … nhất" with up to 5 words between | all templates | Keep, add a mechanical case ("Máy nào có ít lỗi nhất?" → ascending). |
| 5 | `routers/ops.py` suggestions: template starters lead for every template | all templates' suggestion list | Keep only if mechanical's list still makes sense; add a test. Otherwise gate to PMO. |
| 6 | `sql_engine._decision_metadata` explanation text changed for everyone | all templates (copy) | Keep (generic copy is better), list it in the PR. |
| 7 | `request_intent` ANALYTICS pattern gains "quá hạn/bao nhiêu/tỷ lệ/…" | classifier for all templates | Run `pytest tests/backend -q -k intent`, list it in the PR. |
| 8 | `routers/query._resolve_workspace_template_slug` honours a non-heavy template on the `default` org | `default` org only | Confirm the prod `default` org's `industry` (if empty or heavy, there's no prod effect); list it in the PR. |
| 9 | FE ungated PMO chips + generic fallback | all templates | Fixed in Task 8. |

- [ ] Do #1 with a test: under `RequestContext(org_id="mechanical_manufacturing")`, `_detect_primary_dimension_intent("Top khách hàng theo doanh thu")` must return the same value as on `v7-fast-track` (write the expected value from running it on `v7-fast-track`).
- [ ] Add the tests for #2–#5, run `python tests/eval/mechanical_manufacturing_eval.py --connector sqlite` on both branches and paste both summaries into the PR.
- [ ] Commit `test(pmo-p0-9): guard shared changes; narrow primary-dimension gate to PMO`

---

## Task 10 · Gates, eval, PR

- [ ] Restart the BE, `rm -rf .cache`, reload the dataset if the PG volume was recreated, run `python tests/eval/pmo_task_tracking_eval.py --json /tmp/pmo-after.json`. **P0 must be 37/37.** P1 is informational.
- [ ] Run every gate in the non-negotiables. Paste the numbers into the PR.
- [ ] Re-run the report-review POC once (`python scripts/poc_report_review.py`; your risk #5) and note the result.
- [ ] Push `feature/pmo-task-tracking`, open a PR **into `v7-fast-track`** (do not merge). PR body: before/after eval table (per category), the "Shared changes" list from Task 9, cache tag `sql-v108-pmo-p0-task-grain`, and the Postgres lane result. Tell CTO when it's up.

---

## P1 backlog (NOT in this brief; the golden P1 items track them)

- **Normalize `due_date` at load time** into a normalized date, due quarter and a closed flag (40 rows say "Đóng"; a row can hold several "i) … ii) …" deadlines, so pick the earliest open one). This unlocks F3/F5 properly and "sắp đến hạn".
- **Carry-over via `incurred_period`** (M = new this meeting, PS = raised at the previous meeting, C-mm/yyyy / GB-mm/yyyy = older). The oldest is GB-06/2018. Covers E1–E4.
- **Data-quality shapes**: missing status (280 tasks), overdue without explanation (only 5.6% explained) (Q1–Q4). This is what Tổ công tác chases by hand.
- **LLM summary of the text columns** (why / board comments) with subtask-code citations, plus `report_review` reading `execution_summary` + `task_force_comments`, not only `overdue_reason` (13 rows).
- `task_code` filter ("nhiệm vụ 2026-065", N5; the LLM path currently aliases PMO columns with heavy names such as `task_code AS work_package_id`), follow-up refinements ("Chỉ tính nhiệm vụ trọng tâm thôi", M3b), and "Tỷ lệ hoàn thành NVTT" (H1, Ban KHĐT's KPI; no "Hoàn thành" status in T08).
- A one-click "Báo cáo giao ban Ban X" artifact following the Khung (reuse `artifact_store` + PDF export). A Ban (12) vs Đơn vị (18) dimension.
- A prod path: tenant provisioning + import for PMO (today: a one-off script into local `public`), and a default "latest snapshot" filter before the second NVTT period arrives (otherwise every count multiplies by the number of periods).
