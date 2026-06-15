"""Heavy-first "stability net" (Part 2) — CI guard.

Drive each non-heavy template's question bank through the real planner -> deterministic
SQL path and assert NO heavy-only table leaks (`detect_heavy_leak == []`). Catches a
non-heavy builder that emits or routes to a heavy-only table BEFORE it reaches prod.

Blind spot (documented on purpose): fixtures != prod imported data, and CI has no real
LLM key, so only the DETERMINISTIC path is exercised here. The runtime detector
(test_heavy_leak_detector + the `_execute_sql_query` hook) is the complement that covers
the LLM path and prod's real imported data — not redundant with this.
"""
from __future__ import annotations

import json
import sys
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT / "backend"))
sys.path.insert(0, str(Path(__file__).resolve().parent))  # for the sibling question bank

from planner import heuristic_plan
from planner_sql import build_deterministic_sql
from request_context import RequestContext, request_context_scope
from sql_engine import detect_heavy_leak

NONHEAVY = ("commerce_logistics", "real_estate_services", "mechanical_manufacturing")


def _golden_questions(template: str) -> list[str]:
    path = ROOT / "templates" / template / "eval_golden_set.jsonl"
    out: list[str] = []
    if path.exists():
        for line in path.read_text(encoding="utf-8").splitlines():
            line = line.strip()
            if not line:
                continue
            row = json.loads(line)
            q = row.get("q") or row.get("question")
            if q:
                out.append(q)
    return out


def _bank(template: str) -> list[str]:
    qs = list(_golden_questions(template))
    try:  # reuse the role-played common-question bank when collectable
        from test_nonheavy_core_coverage import CORE_QUESTIONS
        qs += CORE_QUESTIONS.get(template, [])
    except Exception:
        pass
    return qs


@pytest.mark.parametrize("template", NONHEAVY)
def test_nonheavy_deterministic_bank_has_no_heavy_leak(template: str) -> None:
    fired = 0
    leaks: list[tuple[str, list[str]]] = []
    with request_context_scope(RequestContext(org_id=template)):
        for question in _bank(template):
            plan = heuristic_plan(question)
            sql = build_deterministic_sql(plan, None)
            if not sql:
                continue  # routes to the LLM path — covered by the runtime detector
            fired += 1
            leaked = detect_heavy_leak(sql, template)
            if leaked:
                leaks.append((question, leaked))
    # Non-vacuous: the bank must actually exercise deterministic builders, else the
    # guard would "pass" while testing nothing.
    assert fired >= 5, f"{template}: only {fired} deterministic SQL produced — guard is vacuous"
    assert not leaks, f"{template} heavy-table leaks in deterministic builders: {leaks}"
