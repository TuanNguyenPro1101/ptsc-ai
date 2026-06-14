"""M2 (prod QA round 3): a follow-up whose KPI is orthogonal to the previous
turn must NOT inherit the prior scope.

After "Top 5 khách hàng theo doanh thu", asking "OEE theo ngày trong tháng gần
nhất" used to inherit the customer scope (a temporal-refinement phrase makes it
look like a follow-up), producing a mixed ``customer:trend:oee`` plan that
demands ``dim_customer`` and fails. The fix is a template-aware implicit
topic-switch gate in ``SessionContextStore.get_followup_context`` that returns no
context (and clears focus) on an orthogonal-KPI follow-up — while keeping genuine
back-reference refinements ("…của họ") and same-metric refinements.
"""
from __future__ import annotations

import sys
from pathlib import Path
from unittest.mock import patch

BACKEND_DIR = Path(__file__).resolve().parents[2] / "backend"
if str(BACKEND_DIR) not in sys.path:
    sys.path.insert(0, str(BACKEND_DIR))

from conversation_context import SessionContextStore
from request_context import RequestContext, request_context_scope


def _mech_ctx():
    org_id = "mech-followup-topic"
    return patch(
        "org_store.get_org",
        return_value={"org_id": org_id, "industry": "mechanical_manufacturing", "plan": "growth"},
    ), request_context_scope(RequestContext(org_id=org_id))


def _store_with_customer_turn() -> SessionContextStore:
    store = SessionContextStore()
    store.record_turn(
        "s",
        "Top 5 khách hàng theo doanh thu",
        "SELECT customer_name, sales_revenue FROM x",
        ["customer_name", "sales_revenue"],
        [{"customer_name": "Acme", "sales_revenue": 337}],
        planner={
            "intent": "customer",
            "query_mode": "ranking",
            "kpis": ["sales_revenue"],
            "dimensions": ["customer_name"],
            "ranking_metric": "sales_revenue",
            "rationale": "heuristic-planner",
        },
    )
    return store


def test_orthogonal_kpi_followup_clears_scope():
    """OEE / downtime after a customer/revenue query → no inherited context."""
    org_patch, ctx = _mech_ctx()
    with org_patch, ctx:
        assert _store_with_customer_turn().get_followup_context("s", "OEE theo ngày trong tháng gần nhất") is None
        assert _store_with_customer_turn().get_followup_context("s", "downtime theo máy trong tháng gần nhất") is None


def test_backreference_refinement_keeps_scope():
    """A pronoun/group back-reference ("…của họ", "nhóm đó") keeps the customer
    scope even with a new metric — it genuinely refers to the prior result."""
    org_patch, ctx = _mech_ctx()
    with org_patch, ctx:
        kept = _store_with_customer_turn().get_followup_context("s", "biên lợi nhuận của họ trong tháng gần nhất")
        assert kept is not None
        assert (kept.get("previous_planner") or {}).get("intent") == "customer"

        kept2 = _store_with_customer_turn().get_followup_context("s", "còn nhóm đó thì lợi nhuận thế nào")
        assert kept2 is not None


def test_same_metric_and_pure_temporal_refinement_keep_scope():
    """A same-metric follow-up or a bare temporal refinement is not a topic
    switch — scope is preserved (no over-reset)."""
    org_patch, ctx = _mech_ctx()
    with org_patch, ctx:
        assert _store_with_customer_turn().get_followup_context("s", "trong tháng gần nhất") is not None
        assert _store_with_customer_turn().get_followup_context("s", "còn doanh thu thì sao") is not None


def test_topic_switch_needs_a_previous_kpi():
    """Fail-open: with no previous-plan KPIs, the gate never fires."""
    org_patch, ctx = _mech_ctx()
    with org_patch, ctx:
        store = SessionContextStore()
        store.record_turn(
            "s", "danh sách máy", "SELECT machine_name FROM dim_machine", ["machine_name"],
            [{"machine_name": "CNC-1"}], planner={"intent": "generic", "kpis": []},
        )
        # No prev KPIs → _is_kpi_topic_switch returns False (does not force a reset).
        assert store._is_kpi_topic_switch("OEE theo ngày trong tháng gần nhất", {"kpis": []}) is False
