"""M2: user-memory injection (read-path) tests.

The activation of the M1 capture into personalization. Pins the four AC
properties from the brief:

- **Number-invariance (critical):** the planner / SQL path has ZERO dependency
  on user memory — identical SQL with and without injection + affinities.
- **Ranking effect:** a learned KPI/dimension affinity bubbles the matching
  suggestion up (matched via its Vietnamese label, not just the English key).
- **Fail-open:** a store error degrades to the original (unranked) order.
- **Delete-removes-effect / flag-off:** no affinity (or flag off, or anonymous)
  → the list is returned untouched.

Injection only reorders a text list and seeds a narrative persona — it never
adds/drops/edits a suggestion and never touches a number.
"""

from __future__ import annotations

import sys
from pathlib import Path

import pytest

BACKEND_DIR = Path(__file__).resolve().parents[2] / "backend"
if str(BACKEND_DIR) not in sys.path:
    sys.path.insert(0, str(BACKEND_DIR))

import user_memory_inject as umi  # noqa: E402
from config import settings  # noqa: E402

_SUGGESTIONS = [
    "Doanh thu theo tháng",
    "Công nợ khách hàng quá hạn",
    "Lợi nhuận theo dự án",
    "Tồn kho theo kho",
]


@pytest.fixture
def inject_on(monkeypatch):
    monkeypatch.setattr(settings, "USER_MEMORY_INJECT", True)


def _patch_signals(monkeypatch, entries):
    import user_memory_store

    monkeypatch.setattr(
        user_memory_store, "list_entries", lambda *, org_id, user_id: list(entries)
    )


# ─── flag / context gating ────────────────────────────────────────────────────

def test_flag_off_is_noop(monkeypatch):
    monkeypatch.setattr(settings, "USER_MEMORY_INJECT", False)
    _patch_signals(monkeypatch, [{"kind": "kpi_affinity", "key": "profit", "hits": 9}])
    out = umi.rank_suggestions(_SUGGESTIONS, access_context={"org_id": "o", "user_id": "u"})
    assert out == _SUGGESTIONS


def test_anonymous_user_is_noop(inject_on, monkeypatch):
    _patch_signals(monkeypatch, [{"kind": "kpi_affinity", "key": "profit", "hits": 9}])
    out = umi.rank_suggestions(_SUGGESTIONS, access_context={"org_id": "o", "user_id": "anonymous"})
    assert out == _SUGGESTIONS


def test_no_affinity_is_noop(inject_on, monkeypatch):
    """Delete-removes-effect: once the user's signals are gone, ordering reverts."""
    _patch_signals(monkeypatch, [])
    out = umi.rank_suggestions(_SUGGESTIONS, access_context={"org_id": "o", "user_id": "u"})
    assert out == _SUGGESTIONS


# ─── ranking effect ───────────────────────────────────────────────────────────

def test_kpi_affinity_promotes_matching_suggestion(inject_on, monkeypatch):
    _patch_signals(monkeypatch, [{"kind": "kpi_affinity", "key": "profit", "hits": 9}])
    out = umi.rank_suggestions(_SUGGESTIONS, access_context={"org_id": "o", "user_id": "u"})
    # 'profit' → label 'lợi nhuận' → that suggestion rises to the top.
    assert out[0] == "Lợi nhuận theo dự án"
    # Reorder only: same multiset, nothing dropped or edited.
    assert sorted(out) == sorted(_SUGGESTIONS)


def test_higher_hits_outranks_lower(inject_on, monkeypatch):
    _patch_signals(monkeypatch, [
        {"kind": "kpi_affinity", "key": "revenue", "hits": 2},
        {"kind": "kpi_affinity", "key": "profit", "hits": 20},
    ])
    out = umi.rank_suggestions(_SUGGESTIONS, access_context={"org_id": "o", "user_id": "u"})
    # profit (20 hits) ranks above revenue (2 hits) → 'Lợi nhuận' before 'Doanh thu'.
    assert out.index("Lợi nhuận theo dự án") < out.index("Doanh thu theo tháng")


def test_unmatched_items_keep_relative_order(inject_on, monkeypatch):
    _patch_signals(monkeypatch, [{"kind": "kpi_affinity", "key": "profit", "hits": 9}])
    out = umi.rank_suggestions(_SUGGESTIONS, access_context={"org_id": "o", "user_id": "u"})
    # Among the non-matching items, original order is preserved (stable sort).
    assert out.index("Doanh thu theo tháng") < out.index("Công nợ khách hàng quá hạn") < out.index("Tồn kho theo kho")


# ─── fail-open ────────────────────────────────────────────────────────────────

def test_store_error_is_fail_open(inject_on, monkeypatch):
    import user_memory_store

    def _boom(*, org_id, user_id):
        raise RuntimeError("store down")

    monkeypatch.setattr(user_memory_store, "list_entries", _boom)
    out = umi.rank_suggestions(_SUGGESTIONS, access_context={"org_id": "o", "user_id": "u"})
    assert out == _SUGGESTIONS  # degrades to the original order, never raises


# ─── default lens (persona) ───────────────────────────────────────────────────

def test_preferred_persona_returns_top_lens(inject_on, monkeypatch):
    _patch_signals(monkeypatch, [{"kind": "persona_lens", "key": "cfo", "hits": 5}])
    assert umi.preferred_persona(access_context={"org_id": "o", "user_id": "u"}) == "cfo"


def test_resolve_persona_id_explicit_wins(inject_on, monkeypatch):
    _patch_signals(monkeypatch, [{"kind": "persona_lens", "key": "cfo", "hits": 5}])
    # An explicit selection always overrides the learned default.
    assert umi.resolve_persona_id("ceo", access_context={"org_id": "o", "user_id": "u"}) == "ceo"
    # No explicit selection → fall back to the learned lens.
    assert umi.resolve_persona_id("", access_context={"org_id": "o", "user_id": "u"}) == "cfo"


def test_preferred_persona_flag_off_is_empty(monkeypatch):
    monkeypatch.setattr(settings, "USER_MEMORY_INJECT", False)
    _patch_signals(monkeypatch, [{"kind": "persona_lens", "key": "cfo", "hits": 5}])
    assert umi.preferred_persona(access_context={"org_id": "o", "user_id": "u"}) == ""


# ─── number-invariance (critical) ─────────────────────────────────────────────

def test_planner_sql_is_invariant_to_user_memory(monkeypatch):
    """The planner / SQL path must NOT depend on user memory. Same question →
    byte-identical SQL whether injection is off, or on with strong affinities."""
    from request_context import RequestContext, request_context_scope

    def _sql_for(flag: bool):
        monkeypatch.setattr(settings, "USER_MEMORY_INJECT", flag)
        import user_memory_store

        monkeypatch.setattr(
            user_memory_store, "list_entries",
            lambda *, org_id, user_id: [
                {"kind": "kpi_affinity", "key": "billing_gap", "hits": 99},
                {"kind": "dimension_affinity", "key": "customer_name", "hits": 99},
            ],
        )
        with request_context_scope(RequestContext(org_id="heavy_industry")):
            from planner import heuristic_plan
            from planner_sql import build_deterministic_sql

            plan = heuristic_plan("Top 5 dự án theo lợi nhuận")
            return build_deterministic_sql(plan, None)

    sql_off = _sql_for(False)
    sql_on = _sql_for(True)
    assert sql_off == sql_on
    assert sql_on  # sanity: the question is answerable (non-empty SQL)
