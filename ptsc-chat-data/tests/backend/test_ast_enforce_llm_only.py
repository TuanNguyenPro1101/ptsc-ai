"""Tests for T2 AST enforce — LLM-only enforcement, deterministic exempt.

Verifies:
- SQL_AST_MODE=enforce + strategy=llm → rejection on invalid SQL (if sqlglot available)
- SQL_AST_MODE=enforce + strategy=deterministic → shadow only (no rejection)
- SQL_AST_MODE=shadow → never rejects regardless of strategy
- validate_sql_or_raise passes strategy= parameter to ast_validate_or_warn
"""

from __future__ import annotations

import pytest


def _has_sqlglot() -> bool:
    try:
        import sqlglot  # noqa: F401
        return True
    except ImportError:
        return False


# ─── Direct ast_validate_or_warn tests ────────────────────────────────────────

class TestASTValidateStrategyScope:
    def test_shadow_never_rejects_llm(self, monkeypatch):
        import sql_ast_validator
        monkeypatch.setattr(sql_ast_validator, "_AST_MODE", "shadow")
        monkeypatch.setattr(sql_ast_validator, "_ALLOWED_TABLES", {"dim_project"})
        result = sql_ast_validator.ast_validate_or_warn("SELECT * FROM banned_table", strategy="llm")
        assert result is None

    def test_shadow_never_rejects_deterministic(self, monkeypatch):
        import sql_ast_validator
        monkeypatch.setattr(sql_ast_validator, "_AST_MODE", "shadow")
        monkeypatch.setattr(sql_ast_validator, "_ALLOWED_TABLES", {"dim_project"})
        result = sql_ast_validator.ast_validate_or_warn("SELECT * FROM banned_table", strategy="deterministic")
        assert result is None

    def test_enforce_deterministic_still_shadow(self, monkeypatch):
        """Deterministic path must be shadow even in enforce mode."""
        import sql_ast_validator
        monkeypatch.setattr(sql_ast_validator, "_AST_MODE", "enforce")
        monkeypatch.setattr(sql_ast_validator, "_ALLOWED_TABLES", {"dim_project"})
        result = sql_ast_validator.ast_validate_or_warn("SELECT * FROM not_allowed", strategy="deterministic")
        assert result is None  # shadow for deterministic → no rejection

    @pytest.mark.skipif(not _has_sqlglot(), reason="sqlglot not installed")
    def test_enforce_llm_rejects_disallowed_table(self, monkeypatch):
        import sql_ast_validator
        monkeypatch.setattr(sql_ast_validator, "_AST_MODE", "enforce")
        monkeypatch.setattr(sql_ast_validator, "_ALLOWED_TABLES", {"dim_project"})
        result = sql_ast_validator.ast_validate_or_warn(
            "SELECT id FROM secret_table", strategy="llm"
        )
        assert result is not None
        assert "AST validation failed" in result

    @pytest.mark.skipif(not _has_sqlglot(), reason="sqlglot not installed")
    def test_enforce_llm_passes_valid_sql(self, monkeypatch):
        import sql_ast_validator
        monkeypatch.setattr(sql_ast_validator, "_AST_MODE", "enforce")
        monkeypatch.setattr(sql_ast_validator, "_ALLOWED_TABLES", {"dim_project"})
        result = sql_ast_validator.ast_validate_or_warn(
            "SELECT project_id FROM dim_project LIMIT 10", strategy="llm"
        )
        assert result is None

    def test_none_strategy_uses_configured_mode_shadow(self, monkeypatch):
        """strategy=None should respect the configured mode (shadow → None)."""
        import sql_ast_validator
        monkeypatch.setattr(sql_ast_validator, "_AST_MODE", "shadow")
        result = sql_ast_validator.ast_validate_or_warn("SELECT 1", strategy=None)
        assert result is None

    def test_disabled_mode_always_skips(self, monkeypatch):
        import sql_ast_validator
        monkeypatch.setattr(sql_ast_validator, "_AST_MODE", "disabled")
        result = sql_ast_validator.ast_validate_or_warn("DROP TABLE everything", strategy="llm")
        assert result is None


# ─── validate_sql_or_raise passes strategy ────────────────────────────────────

class TestValidateSQLOrRaiseStrategy:
    """Smoke-test that validate_sql_or_raise accepts the strategy= kwarg without error."""

    def test_accepts_strategy_deterministic(self):
        from sql_engine import validate_sql_or_raise
        # Should not raise — simple valid SQL
        result = validate_sql_or_raise(
            "SELECT project_id, revenue FROM fact_project_finance LIMIT 10",
            strategy="deterministic",
        )
        assert "LIMIT" in result

    def test_accepts_strategy_llm(self):
        from sql_engine import validate_sql_or_raise
        result = validate_sql_or_raise(
            "SELECT project_id FROM dim_project LIMIT 5",
            strategy="llm",
        )
        assert "LIMIT" in result

    def test_accepts_no_strategy(self):
        from sql_engine import validate_sql_or_raise
        result = validate_sql_or_raise(
            "SELECT project_id FROM dim_project LIMIT 5",
        )
        assert "LIMIT" in result
