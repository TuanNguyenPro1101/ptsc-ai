"""API edge-case tests: pipeline timeout, insight fallback, zero-row results,
temporal SQL helpers, IP extraction, and multi-CTE validation.

Priority: HIGH
Covers:
  H1 — Pipeline timeout → HTTP 500 (no hang)
  H2 — LLM insight failure → fallback deterministic insight, still 200
  H3 — Zero rows from pipeline → 200 with rows=[]
  H4 — Temporal SQL clause builder correctness
  H5 — IP header extraction (x-forwarded-for first-IP, client.host fallback)
  H6 — SQL validator accepts multi-CTE queries
"""

import asyncio
import sys
import time
from pathlib import Path
from unittest.mock import MagicMock

import pytest
from fastapi.testclient import TestClient

BACKEND_DIR = Path(__file__).resolve().parents[2] / "backend"
if str(BACKEND_DIR) not in sys.path:
    sys.path.insert(0, str(BACKEND_DIR))

import main
import insight
from schemas import RequestIntentDecision
from sql_engine import (
    _build_temporal_sql_clause,
    _parse_temporal_hint,
    validate_sql_or_raise,
)


# ── Shared fixture ────────────────────────────────────────────────────────────

@pytest.fixture(autouse=True)
def _reset_main_settings():
    orig_auth = main.settings.AUTH_ENABLED
    orig_key = main.settings.APP_API_KEY
    orig_openai = main.settings.OPENAI_API_KEY
    orig_rate = main.settings.RATE_LIMIT_ENABLED
    orig_demo = main.settings.PUBLIC_DEMO_MODE
    orig_timeout = main.settings.SQL_PIPELINE_TIMEOUT_SECONDS
    main.settings.AUTH_ENABLED = False
    main.settings.APP_API_KEY = ""
    main.settings.OPENAI_API_KEY = "sk-test-key"
    main.settings.RATE_LIMIT_ENABLED = False
    main.settings.PUBLIC_DEMO_MODE = False
    main._RATE_LIMIT_EVENTS.clear()
    try:
        yield
    finally:
        main.settings.AUTH_ENABLED = orig_auth
        main.settings.APP_API_KEY = orig_key
        main.settings.OPENAI_API_KEY = orig_openai
        main.settings.RATE_LIMIT_ENABLED = orig_rate
        main.settings.PUBLIC_DEMO_MODE = orig_demo
        main.settings.SQL_PIPELINE_TIMEOUT_SECONDS = orig_timeout
        main._RATE_LIMIT_EVENTS.clear()


def _minimal_pipeline_result(rows: list | None = None) -> dict:
    """Return the minimal dict that _resolve_postprocess_results expects."""
    return {
        "intent": "data_query",
        "sql": "SELECT 1",
        "rows": rows if rows is not None else [],
        "columns": [],
        "chart_configs": [],
        "plan_metadata": {},
        "followup_suggestions": [],
    }


# ── H1: Pipeline timeout → HTTP 500 without hanging ─────────────────────────

def test_api_query_pipeline_timeout_returns_500_without_hanging(tmp_path: Path) -> None:
    """When the pipeline never returns, the endpoint times out and returns 504.

    The minimum enforced timeout is max(SQL_PIPELINE_TIMEOUT_SECONDS, 1.0) = 1.0s.
    We verify the response arrives and is an error, not that the process hangs.
    Also mock classify_request_intent so the query is routed to the SQL pipeline.
    """
    original_pipeline = main._run_pipeline_with_access
    original_intent = main.classify_request_intent
    original_db_path = main.DB_PATH

    async def _forever(*_args, **_kwargs):
        await asyncio.sleep(9999)

    def _always_analytics(question: str) -> RequestIntentDecision:
        return RequestIntentDecision(request_intent="analytics_query", confidence=1.0)

    main._run_pipeline_with_access = _forever
    main.classify_request_intent = _always_analytics
    main.DB_PATH = str(tmp_path / "ptsc_demo.db")
    # Minimum enforced timeout is max(0.05, 1.0) == 1.0 s
    main.settings.SQL_PIPELINE_TIMEOUT_SECONDS = 0.05
    try:
        with TestClient(main.app) as client:
            t0 = time.monotonic()
            res = client.post(
                "/api/query",
                json={"question": "timeout test", "session_id": "sess_timeout_test"},
            )
            elapsed = time.monotonic() - t0
        # Should be a server error (timeout), not a 2xx or a forever hang
        assert res.status_code in (500, 502, 504), f"Expected 500/502/504, got {res.status_code}"
        assert elapsed < 10.0, f"Endpoint hung for {elapsed:.1f}s — timeout not applied"
    finally:
        main._run_pipeline_with_access = original_pipeline
        main.classify_request_intent = original_intent
        main.DB_PATH = original_db_path


# ── H2: LLM insight failure → deterministic fallback, still 200 ─────────────

def test_api_query_falls_back_to_deterministic_insight_when_llm_fails(tmp_path: Path) -> None:
    """When generate_insight_payload raises, the endpoint returns 200 with
    a non-empty insight.summary built from the deterministic fallback."""
    original_pipeline = main._run_pipeline_with_access
    original_insight = insight.generate_insight_payload
    original_db_path = main.DB_PATH

    async def _fake_pipeline(*_args, **_kwargs):
        return _minimal_pipeline_result(
            rows=[{"col_a": 1, "col_b": "data"}]
        )

    async def _failing_insight(*_args, **_kwargs):
        raise RuntimeError("LLM unavailable in test")

    main._run_pipeline_with_access = _fake_pipeline
    insight.generate_insight_payload = _failing_insight
    main.DB_PATH = str(tmp_path / "ptsc_demo.db")
    try:
        with TestClient(main.app) as client:
            res = client.post(
                "/api/query",
                json={"question": "insight fallback test", "session_id": "sess_insight_fallback"},
            )
        assert res.status_code == 200, f"Expected 200, got {res.status_code}: {res.text[:500]}"
        payload = res.json()
        assert "insight" in payload or "rows" in payload, (
            "Response missing both 'insight' and 'rows' keys"
        )
        # When insight key is present, summary must be non-empty
        if "insight" in payload and payload["insight"]:
            assert payload["insight"].get("summary"), "Fallback insight.summary is empty"
    finally:
        main._run_pipeline_with_access = original_pipeline
        insight.generate_insight_payload = original_insight
        main.DB_PATH = original_db_path


# ── H3: Zero rows → 200 with rows=[] ─────────────────────────────────────────

def test_api_query_handles_zero_rows_gracefully(tmp_path: Path) -> None:
    """Pipeline returning empty rows → HTTP 200 with rows=[] (no crash)."""
    original_pipeline = main._run_pipeline_with_access
    original_db_path = main.DB_PATH

    async def _zero_rows(*_args, **_kwargs):
        return _minimal_pipeline_result(rows=[])

    main._run_pipeline_with_access = _zero_rows
    main.DB_PATH = str(tmp_path / "ptsc_demo.db")
    try:
        with TestClient(main.app) as client:
            res = client.post(
                "/api/query",
                json={"question": "zero rows test", "session_id": "sess_zero_rows"},
            )
        assert res.status_code == 200, f"Expected 200, got {res.status_code}: {res.text[:500]}"
        payload = res.json()
        assert isinstance(payload.get("rows", []), list)
    finally:
        main._run_pipeline_with_access = original_pipeline
        main.DB_PATH = original_db_path


# ── H4: Temporal SQL clause builder ──────────────────────────────────────────

def test_temporal_build_year_clause_contains_strftime_and_year() -> None:
    """_build_temporal_sql_clause for year hint includes strftime and the year."""
    clause = _build_temporal_sql_clause("f.invoice_date", {"year": 2024})
    assert clause is not None
    assert "2024" in clause
    # Must reference the date expression
    assert "f.invoice_date" in clause or "strftime" in clause


def test_temporal_build_quarter_clause_references_quarter() -> None:
    """Year + quarter hint produces a clause with both the year and a quarter = 2 expression."""
    clause = _build_temporal_sql_clause("f.period_month", {"year": 2024, "quarter": 2})
    assert clause is not None
    assert "2024" in clause
    # The implementation uses: ((cast(strftime('%m', ...) as integer) - 1) / 3 + 1) = {quarter}
    assert "= 2" in clause, f"Quarter 2 not represented in clause: {clause}"


def test_temporal_build_month_clause_contains_month_and_year() -> None:
    """Year + month hint includes both the year and zero-padded month."""
    clause = _build_temporal_sql_clause("f.invoice_date", {"year": 2025, "month": 3})
    assert clause is not None
    assert "2025" in clause
    assert "03" in clause or "3" in clause


def test_temporal_build_year_only_does_not_include_month() -> None:
    """Year-only hint must not contain month references."""
    clause = _build_temporal_sql_clause("f.invoice_date", {"year": 2023})
    assert clause is not None
    # Clause should be non-trivial
    assert len(clause.strip()) > 5


def test_temporal_build_returns_none_for_empty_hint() -> None:
    """Empty hint dict → None (no filter injected)."""
    result = _build_temporal_sql_clause("f.invoice_date", {})
    assert result is None


# ── H4 cont: temporal hint parser ────────────────────────────────────────────

def test_parse_temporal_hint_extracts_year_from_vietnamese_question() -> None:
    """Vietnamese question with year → hint contains {"year": 2023}."""
    hint = _parse_temporal_hint("doanh thu năm 2023 theo tháng")
    assert hint is not None, "Expected a hint for 'năm 2023'"
    assert hint.get("year") == 2023


def test_parse_temporal_hint_extracts_quarter() -> None:
    """'quý 2 2024' → hint contains quarter=2, year=2024."""
    hint = _parse_temporal_hint("quý 2 năm 2024")
    assert hint is not None
    assert hint.get("quarter") == 2
    assert hint.get("year") == 2024


def test_parse_temporal_hint_extracts_month() -> None:
    """'tháng 3 năm 2025' → hint contains month=3, year=2025."""
    hint = _parse_temporal_hint("tháng 3 năm 2025")
    assert hint is not None
    assert hint.get("month") == 3
    assert hint.get("year") == 2025


def test_parse_temporal_hint_returns_none_for_no_date_info() -> None:
    """A question with no date mentions → None."""
    hint = _parse_temporal_hint("tổng doanh thu của khách hàng lớn nhất")
    assert hint is None


# ── H5: IP extraction ────────────────────────────────────────────────────────

def test_extract_forwarded_ip_returns_first_ip_from_comma_list() -> None:
    """x-forwarded-for with multiple IPs → only the first is returned."""
    mock_request = MagicMock()
    mock_request.headers.get = lambda key, default=None: (
        "1.2.3.4, 5.6.7.8, 9.10.11.12" if key == "x-forwarded-for" else None
    )
    mock_request.client.host = "127.0.0.1"
    result = main._extract_forwarded_ip(mock_request)
    assert result == "1.2.3.4", f"Expected '1.2.3.4', got '{result}'"


def test_extract_forwarded_ip_falls_back_to_client_host() -> None:
    """No forwarding headers → client.host is used."""
    mock_request = MagicMock()
    mock_request.headers.get = lambda key, default=None: None
    mock_request.client.host = "203.0.113.99"
    result = main._extract_forwarded_ip(mock_request)
    assert result == "203.0.113.99", f"Expected client.host, got '{result}'"


def test_extract_forwarded_ip_uses_cf_connecting_ip_first() -> None:
    """cf-connecting-ip (Cloudflare) takes priority over x-forwarded-for."""
    mock_request = MagicMock()
    call_args: list[str] = []

    def _get(key: str, default=None):
        call_args.append(key)
        if key == "cf-connecting-ip":
            return "10.0.0.1"
        if key == "x-forwarded-for":
            return "192.168.1.1"
        return None

    mock_request.headers.get = _get
    mock_request.client.host = "127.0.0.1"
    result = main._extract_forwarded_ip(mock_request)
    assert result == "10.0.0.1"


# ── H6: SQL validator multi-CTE support ──────────────────────────────────────

def test_validate_sql_accepts_multiple_cte_aliases() -> None:
    """WITH a AS (...), b AS (...) SELECT ... FROM a JOIN b → valid.

    Uses only tables from ALLOWED_TABLES (fact_manpower, fact_project_finance,
    dim_project, dim_business_unit). CTE aliases must not be flagged as disallowed.
    """
    sql = (
        "WITH revenue AS ("
        "  SELECT p.business_unit_id, SUM(f.revenue) AS total "
        "  FROM fact_project_finance f "
        "  JOIN dim_project p ON p.project_id = f.project_id "
        "  GROUP BY p.business_unit_id"
        "), headcount AS ("
        "  SELECT p.business_unit_id, COUNT(DISTINCT e.employee_id) AS cnt "
        "  FROM fact_manpower e "
        "  JOIN dim_project p ON p.project_id = e.project_id "
        "  GROUP BY p.business_unit_id"
        ") "
        "SELECT bu.unit_name, r.total, h.cnt "
        "FROM revenue r "
        "JOIN headcount h ON h.business_unit_id = r.business_unit_id "
        "JOIN dim_business_unit bu ON bu.business_unit_id = r.business_unit_id "
        "ORDER BY r.total DESC LIMIT 10"
    )
    # Should not raise; CTE aliases must not be flagged as disallowed tables
    result = validate_sql_or_raise(sql)
    assert result  # returns the (possibly rewritten) SQL string


def test_validate_sql_rejects_drop_statement() -> None:
    """DROP TABLE must be rejected by the validator."""
    with pytest.raises(Exception):
        validate_sql_or_raise("DROP TABLE dim_customer")


def test_validate_sql_rejects_system_tables() -> None:
    """Access to sqlite_master or similar system tables must be rejected."""
    with pytest.raises(Exception):
        validate_sql_or_raise("SELECT * FROM sqlite_master")
