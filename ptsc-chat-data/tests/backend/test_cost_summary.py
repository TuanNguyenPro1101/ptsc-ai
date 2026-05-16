"""Tests for the LLM cost summary aggregation (P1/D2)."""

import sqlite3
import sys
from datetime import datetime, timedelta, timezone
from pathlib import Path

BACKEND_DIR = Path(__file__).resolve().parents[2] / "backend"
if str(BACKEND_DIR) not in sys.path:
    sys.path.insert(0, str(BACKEND_DIR))

import main as backend_main


def _now_iso(offset_minutes: int = 0) -> str:
    naive_utc = datetime.now(timezone.utc).replace(tzinfo=None)
    return (naive_utc + timedelta(minutes=offset_minutes)).isoformat() + "Z"


def _seed_audit_row(conn: sqlite3.Connection, *, query_id: str, llm_tier: str, cost: float, decision_mode: str, cache_layer: str, days_old: int = 0) -> None:
    naive_utc = datetime.now(timezone.utc).replace(tzinfo=None)
    ts = (naive_utc - timedelta(days=days_old)).isoformat() + "Z"
    conn.execute(
        """
        INSERT INTO audit_log (
            query_id, user_id, user_role, session_id, question, sql, tables_used,
            row_count, duration_ms, connector, status, error,
            decision_mode, llm_tier, prompt_tokens, completion_tokens, estimated_cost_usd, cache_layer,
            created_at
        ) VALUES (?, 'u1', 'analyst', 'sess', 'q', 'SELECT 1', '[]', 0, 100, 'sqlite', 'ok', NULL,
                  ?, ?, 50, 100, ?, ?, ?)
        """,
        (query_id, decision_mode, llm_tier, cost, cache_layer, ts),
    )


def test_cost_summary_aggregates_today_and_7d_by_tier(tmp_path, monkeypatch) -> None:
    db_file = tmp_path / "ptsc_audit.db"
    monkeypatch.setattr(backend_main, "DB_PATH", str(db_file))
    monkeypatch.setattr(backend_main.settings, "OPERATIONS_STORE", "sqlite")
    backend_main._ensure_pilot_tables()

    with sqlite3.connect(db_file) as conn:
        # Today
        _seed_audit_row(conn, query_id="t1", llm_tier="sql", cost=0.0012, decision_mode="auto", cache_layer="cache", days_old=0)
        _seed_audit_row(conn, query_id="t2", llm_tier="intent", cost=0.0001, decision_mode="auto", cache_layer="", days_old=0)
        _seed_audit_row(conn, query_id="t3", llm_tier="sql", cost=0.0008, decision_mode="auto_with_explain", cache_layer="semantic_cache", days_old=0)
        # 6 days ago (within 7d window but not today)
        _seed_audit_row(conn, query_id="w1", llm_tier="reasoning", cost=0.0050, decision_mode="clarification", cache_layer="", days_old=6)
        # 30 days ago (outside 7d window)
        _seed_audit_row(conn, query_id="o1", llm_tier="sql", cost=0.9999, decision_mode="auto", cache_layer="", days_old=30)
        conn.commit()

    summary = backend_main._get_cost_summary_sync()

    # Today total: 0.0012 + 0.0001 + 0.0008 = 0.0021
    assert summary["cost_total_usd_today"] == pytest_approx(0.0021)
    # 7d total: 0.0021 + 0.0050 = 0.0071 (excludes 30-day-old row)
    assert summary["cost_total_usd_7d"] == pytest_approx(0.0071)
    # Per-query today: 0.0021 / 3
    assert summary["cost_per_query_today"] == pytest_approx(0.0021 / 3)
    # Tier rollup includes both today's tiers
    assert summary["cost_by_tier_today"].get("sql") == pytest_approx(0.0020)
    assert summary["cost_by_tier_today"].get("intent") == pytest_approx(0.0001)
    assert "reasoning" not in summary["cost_by_tier_today"]
    # 7d tier rollup includes the 6-day-old reasoning row
    assert summary["cost_by_tier_7d"].get("reasoning") == pytest_approx(0.0050)
    # Decision modes seen in 7d
    assert summary["decision_mode_counts"].get("auto") == 2
    assert summary["decision_mode_counts"].get("auto_with_explain") == 1
    assert summary["decision_mode_counts"].get("clarification") == 1
    # Cache layer seen in 7d
    assert summary["cache_layer_counts"].get("cache") == 1
    assert summary["cache_layer_counts"].get("semantic_cache") == 1
    assert summary["cache_layer_counts"].get("none") == 2  # untiered/empty layer rows


def test_cost_summary_returns_zeros_when_audit_empty(tmp_path, monkeypatch) -> None:
    db_file = tmp_path / "ptsc_empty.db"
    monkeypatch.setattr(backend_main, "DB_PATH", str(db_file))
    monkeypatch.setattr(backend_main.settings, "OPERATIONS_STORE", "sqlite")
    backend_main._ensure_pilot_tables()

    summary = backend_main._get_cost_summary_sync()
    assert summary["cost_total_usd_today"] == 0.0
    assert summary["cost_total_usd_7d"] == 0.0
    assert summary["cost_per_query_today"] == 0.0
    assert summary["cost_by_tier_today"] == {}
    assert summary["cost_by_tier_7d"] == {}


def pytest_approx(value: float, tol: float = 1e-6):
    """Tiny shim — pytest.approx is not imported because we want to keep the
    module light. Returns a comparator object."""
    class _Approx:
        def __eq__(self, other):
            return abs(float(other) - value) < tol
        def __repr__(self):
            return f"≈{value}"
    return _Approx()
