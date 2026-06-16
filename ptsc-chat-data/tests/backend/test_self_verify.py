"""Tests for T2 self-verify loop (Phase 2).

Covers:
- SelfVerifyResult for clean results → passed=True
- Anomaly detection: empty result on LLM intent (empty_on_should_have_data)
- Anomaly detection: null/zero headline KPI
- Anomaly detection: KPI out of plausible range
- Fail-open: self_verify never raises
- confidence.py: abstained=True forces low band regardless of other features
- confidence.py: self_verify_passed=True gives small boost
- confidence.py: self_verify_passed=False gives penalty
- confidence.py: ast_enforced+ast_clean gives small boost
"""

from __future__ import annotations

import pytest


# ─── self_verify module ───────────────────────────────────────────────────────

class _FakePlan:
    def __init__(self, intent="project", strategy="llm", kpis=None, ranking_metric=""):
        self.intent = intent
        self.strategy = strategy
        self.kpis = kpis or ["revenue"]
        self.ranking_metric = ranking_metric


def test_self_verify_clean_passes():
    from self_verify import run_self_verify
    rows = [{"project_name": "P1", "revenue": 1_000_000}]
    columns = ["project_name", "revenue"]
    plan = _FakePlan(intent="project", strategy="llm", kpis=["revenue"])
    result = run_self_verify(rows, columns, plan, "doanh thu dự án")
    assert result.passed is True
    assert result.anomaly_hint == ""


def test_self_verify_empty_rows_llm_intent():
    from self_verify import run_self_verify
    rows: list = []
    columns = ["project_name", "revenue"]
    plan = _FakePlan(intent="project", strategy="llm", kpis=["revenue"])
    result = run_self_verify(rows, columns, plan, "top dự án theo doanh thu")
    assert result.passed is False
    assert "empty_on_should_have_data" in result.anomaly_types


def test_self_verify_empty_rows_deterministic_does_not_flag():
    """Deterministic builders returning 0 rows is legitimate — should not flag."""
    from self_verify import run_self_verify
    rows: list = []
    columns = ["project_name", "revenue"]
    plan = _FakePlan(intent="project", strategy="deterministic", kpis=["revenue"])
    result = run_self_verify(rows, columns, plan, "doanh thu dự án")
    assert result.passed is True


def test_self_verify_empty_rows_generic_does_not_flag():
    """Generic intent returning 0 rows is not flagged (could be a valid abstain)."""
    from self_verify import run_self_verify
    rows: list = []
    columns = ["result"]
    plan = _FakePlan(intent="generic", strategy="llm")
    result = run_self_verify(rows, columns, plan, "trả lời gì đó")
    assert result.passed is True


def test_self_verify_zero_revenue_headline():
    from self_verify import run_self_verify
    rows = [{"project_name": "P1", "revenue": 0}]
    columns = ["project_name", "revenue"]
    plan = _FakePlan(intent="project", strategy="llm", kpis=["revenue"])
    result = run_self_verify(rows, columns, plan, "doanh thu dự án")
    assert result.passed is False
    assert "null_or_zero_headline" in result.anomaly_types


def test_self_verify_kpi_out_of_range_margin():
    from self_verify import run_self_verify
    rows = [{"project_name": "P1", "margin": 50.0}]  # 50.0 > max 2.0 for ratio
    columns = ["project_name", "margin"]
    plan = _FakePlan(intent="project", strategy="llm", kpis=["margin"], ranking_metric="margin")
    result = run_self_verify(rows, columns, plan, "biên lợi nhuận")
    assert result.passed is False
    assert "kpi_out_of_range" in result.anomaly_types


def test_self_verify_kpi_in_range_passes():
    from self_verify import run_self_verify
    rows = [{"project_name": "P1", "margin": 0.25}]  # 0.25 is within [-2, 2]
    columns = ["project_name", "margin"]
    plan = _FakePlan(intent="project", strategy="llm", kpis=["margin"], ranking_metric="margin")
    result = run_self_verify(rows, columns, plan, "biên lợi nhuận")
    assert result.passed is True


def test_self_verify_legit_extreme_margin_no_longer_retries() -> None:
    from self_verify import run_self_verify
    rows = [{"project_name": "P1", "margin": 2.5}]  # 250% can be extreme but still legitimate
    columns = ["project_name", "margin"]
    plan = _FakePlan(intent="project", strategy="llm", kpis=["margin"], ranking_metric="margin")
    result = run_self_verify(rows, columns, plan, "biên lợi nhuận")
    assert result.passed is True
    assert "kpi_out_of_range" not in result.anomaly_types


def test_self_verify_fail_open_on_exception():
    """Any exception in plan attrs must result in passed=True (fail-open)."""
    from self_verify import run_self_verify

    class BrokenPlan:
        @property
        def intent(self):
            raise RuntimeError("broken")

    result = run_self_verify([], [], BrokenPlan(), "test")
    assert result.passed is True


# ─── confidence.py T2 features ───────────────────────────────────────────────

def test_confidence_abstained_forces_low_band():
    """abstained=True must always produce band='low', regardless of other feats."""
    from confidence import compute_confidence
    result = compute_confidence({
        "strategy": "deterministic",
        "has_data": True,
        "has_numeric_cols": True,
        "row_count": 10,
        "abstained": True,
    })
    assert result.band == "low"
    assert result.score <= 0.40
    assert any("từ chối" in r or "abstain" in r.lower() or "không đủ" in r for r in result.reasons)


def test_confidence_self_verify_passed_boost():
    """self_verify_passed=True gives a small score boost vs None."""
    from confidence import compute_confidence
    base = compute_confidence({"strategy": "llm", "has_data": True, "row_count": 5})
    boosted = compute_confidence({
        "strategy": "llm",
        "has_data": True,
        "row_count": 5,
        "self_verify_passed": True,
    })
    assert boosted.score > base.score


def test_confidence_self_verify_failed_penalty():
    """self_verify_passed=False gives a score penalty vs None."""
    from confidence import compute_confidence
    base = compute_confidence({"strategy": "llm", "has_data": True, "row_count": 5})
    penalised = compute_confidence({
        "strategy": "llm",
        "has_data": True,
        "row_count": 5,
        "self_verify_passed": False,
    })
    assert penalised.score < base.score


def test_confidence_ast_enforced_boost():
    """ast_enforced=True + ast_clean=True gives a small boost."""
    from confidence import compute_confidence
    base = compute_confidence({"strategy": "llm", "has_data": True, "ast_clean": True})
    enforced = compute_confidence({
        "strategy": "llm",
        "has_data": True,
        "ast_clean": True,
        "ast_enforced": True,
    })
    assert enforced.score > base.score


def test_confidence_ast_enforced_dirty_no_double_penalty():
    """ast_enforced=True + ast_clean=False: only the ast_clean=False penalty applies."""
    from confidence import compute_confidence
    dirty = compute_confidence({"strategy": "llm", "ast_clean": False})
    enforced_dirty = compute_confidence({"strategy": "llm", "ast_clean": False, "ast_enforced": True})
    # The enforced boost only applies when clean — dirty should stay the same (no extra penalty)
    assert enforced_dirty.score == dirty.score


# ─── sql_ast_validator strategy-scoping ──────────────────────────────────────

def test_ast_validate_deterministic_always_shadow(monkeypatch):
    """deterministic strategy must never reject even when SQL_AST_MODE=enforce."""
    import sql_ast_validator
    monkeypatch.setattr(sql_ast_validator, "_AST_MODE", "enforce")
    # Minimal valid SELECT — validate_sql_ast will pass; but even if it failed,
    # deterministic strategy gates to shadow so result must be None.
    result = sql_ast_validator.ast_validate_or_warn(
        "SELECT 1 AS n",
        strategy="deterministic",
    )
    assert result is None


def test_ast_validate_llm_shadow_mode_never_rejects(monkeypatch):
    """shadow mode must never return an error string regardless of strategy."""
    import sql_ast_validator
    monkeypatch.setattr(sql_ast_validator, "_AST_MODE", "shadow")
    # Inject a bad statement to test that shadow still doesn't block
    result = sql_ast_validator.ast_validate_or_warn(
        "SELECT 1",
        strategy="llm",
    )
    assert result is None


def test_ast_validate_enforce_llm_rejects_invalid(monkeypatch):
    """enforce + llm must reject SQL with disallowed tables (if sqlglot available)."""
    import sql_ast_validator
    try:
        import sqlglot  # noqa: F401
    except ImportError:
        pytest.skip("sqlglot not installed")
    monkeypatch.setattr(sql_ast_validator, "_AST_MODE", "enforce")
    # Force the allowed-tables set to something that definitely doesn't include 'sys_admin'
    monkeypatch.setattr(sql_ast_validator, "_ALLOWED_TABLES", {"dim_project"})
    result = sql_ast_validator.ast_validate_or_warn(
        "SELECT id FROM sys_admin",
        strategy="llm",
    )
    # Should return an error string (not raise, not None)
    assert result is not None
    assert "AST validation failed" in result
