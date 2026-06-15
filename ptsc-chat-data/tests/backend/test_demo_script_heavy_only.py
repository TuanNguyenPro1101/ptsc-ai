"""Instance F (heavy-first audit) — demo-script plans are heavy_industry fixtures
and must never sit on a non-heavy (pilot) path.

The q1..q9 demo plans hardcode heavy intents/KPIs. `should_use_demo_script_plan`
used to fire purely on question content (or the global DEMO_SCRIPT_MODE), so a
pilot tenant could be served a canned heavy plan. It is now gated to
heavy_industry. No-context callers default to heavy_industry, so the demo 9q +
DEMO_SCRIPT_MODE demos are unaffected; only real non-heavy tenants are gated out.
"""
from __future__ import annotations

import sys
from pathlib import Path

BACKEND_DIR = Path(__file__).resolve().parents[2] / "backend"
if str(BACKEND_DIR) not in sys.path:
    sys.path.insert(0, str(BACKEND_DIR))

import config
import planner_intent as pi
from request_context import RequestContext, request_context_scope

# exact demo-q1 phrasing (verify_demo_9q_local.py) — content-matches is_strict_demo_script_question
DEMO_Q1 = "Top 5 dự án có lợi nhuận cao nhất quý 1 năm 2024, kèm biên lợi nhuận và so sánh với kế hoạch"

NONHEAVY = ("mechanical_manufacturing", "commerce_logistics", "real_estate_services")


def test_strict_demo_question_is_content_matched():
    # the content gate itself is template-agnostic (regression anchor for the slug)
    assert pi.is_strict_demo_script_question(DEMO_Q1) is True


def test_demo_plan_fires_for_heavy():
    with request_context_scope(RequestContext(org_id="heavy_industry")):
        assert pi.should_use_demo_script_plan(DEMO_Q1) is True


def test_demo_plan_gated_out_for_all_nonheavy_templates():
    for template in NONHEAVY:
        with request_context_scope(RequestContext(org_id=template)):
            assert pi.should_use_demo_script_plan(DEMO_Q1) is False, template


def test_demo_script_mode_does_not_force_demo_on_nonheavy(monkeypatch):
    # DEMO_SCRIPT_MODE forces demo plans — but only for heavy. A pilot tenant must
    # never get a canned heavy plan even with the global demo flag on.
    monkeypatch.setattr(config.settings, "DEMO_SCRIPT_MODE", True)
    with request_context_scope(RequestContext(org_id="heavy_industry")):
        assert pi.should_use_demo_script_plan("bất kỳ câu hỏi nào") is True
    with request_context_scope(RequestContext(org_id="mechanical_manufacturing")):
        assert pi.should_use_demo_script_plan("bất kỳ câu hỏi nào") is False


def test_no_context_defaults_to_heavy_demo_unaffected():
    # the demo 9q script + existing demo tests run without an org context.
    with request_context_scope(RequestContext(org_id=None)):
        assert pi.should_use_demo_script_plan(DEMO_Q1) is True
