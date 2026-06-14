"""Regression: a topic switch must NOT be treated as a refinement follow-up.

Prod QA (mechanical_manufacturing tenant): in one session, after asking a
customer/revenue ranking ("Top 5 khách hàng theo doanh thu"), asking a
different-topic temporal question ("OEE theo ngày trong tháng gần nhất")
was mis-routed as a *refinement* of the previous customer plan — the planner
inherited intent=customer/kpis=[sales_revenue] and dropped the OEE topic.

Root cause: `is_refinement_compatible_with_previous` built `mentioned_kpis`
only from the global heavy-industry `KPI_KEYWORDS` dict, which has no `oee`
(or other mechanical KPI). So `mentioned_kpis` was empty and the guard waved
the topic switch through as compatible.

Fix: also union in the current template's `TEMPLATE_KPI_KEYWORDS` matches, so
"OEE …" yields {'oee'} — not a subset of the previous plan's {'sales_revenue'}
— and the guard correctly rejects it as a topic switch.
"""

import asyncio
import sys
from pathlib import Path
from unittest.mock import patch

BACKEND_DIR = Path(__file__).resolve().parents[2] / "backend"
if str(BACKEND_DIR) not in sys.path:
    sys.path.insert(0, str(BACKEND_DIR))

from planner import build_query_plan, heuristic_plan
from planner_intent import is_refinement_only_followup
from request_context import RequestContext, request_context_scope


def _mech():
    """Context managers that pin the request to a mechanical_manufacturing tenant.

    `org_store.get_org` is mocked and `request_context_scope` sets org_id, so
    `metric_registry.get_current_org_template()` resolves "mechanical_manufacturing".
    Returns a (patch, scope) pair — enter both with a `with` statement.
    """
    oid = "mech-refine"
    return (
        patch(
            "org_store.get_org",
            return_value={"org_id": oid, "industry": "mechanical_manufacturing", "plan": "growth"},
        ),
        request_context_scope(RequestContext(org_id=oid)),
    )


def test_previous_customer_plan_is_revenue_ranking():
    """Sanity: the prior question yields the customer/revenue plan we inherit from."""
    p, scope = _mech()
    with p, scope:
        prev = heuristic_plan("Top 5 khách hàng theo doanh thu")
    assert prev.kpis == ["sales_revenue"]


def test_topic_switch_is_not_a_refinement_followup():
    """THE BUG: OEE-by-day after a customer/revenue query must NOT be a refinement.

    Was True before the fix (mentioned_kpis empty → guard thought compatible).
    """
    p, scope = _mech()
    with p, scope:
        prev = heuristic_plan("Top 5 khách hàng theo doanh thu")
        assert is_refinement_only_followup(
            "OEE theo ngày trong tháng gần nhất", previous_plan=prev
        ) is False


def test_topic_switch_plans_fresh_oee_trend():
    """End-to-end: the topic switch is planned fresh as OEE, not inherited customer."""
    p, scope = _mech()
    with p, scope:
        prev = heuristic_plan("Top 5 khách hàng theo doanh thu")
        plan = asyncio.run(
            build_query_plan(
                "OEE theo ngày trong tháng gần nhất",
                None,
                {
                    "previous_planner": prev.model_dump(),
                    "previous_question": "Top 5 khách hàng theo doanh thu",
                },
            )
        )
    assert "oee" in plan.kpis
    assert plan.intent != "customer"


def test_same_topic_temporal_refinement_still_holds():
    """CONTROL: a genuine same-topic temporal refinement must STILL be a refinement.

    "chỉ tính trong tháng gần nhất" introduces no new KPI, so it should remain a
    refinement of the previous plan — proving the fix didn't over-reject.
    """
    p, scope = _mech()
    with p, scope:
        prev = heuristic_plan("Top 5 khách hàng theo doanh thu")
        assert is_refinement_only_followup(
            "chỉ tính trong tháng gần nhất", previous_plan=prev
        ) is True
