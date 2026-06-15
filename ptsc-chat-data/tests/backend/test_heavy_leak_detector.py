"""Heavy-first "stability net" (Part 1) — runtime heavy-leak detector.

Observability for the "heavy-first default not template-scoped" bug class
(docs/audit/heavy-first-default-class-2026-06-14.md): when a non-heavy tenant's SQL
references a heavy-only table, emit a loud log + Sentry signal. Detection only — it
must never change behaviour or raise into the query path. The amplifier gate (G)
prevents the known path; this catches any residual/unknown path, including on prod
imported data that fixtures can't reproduce.
"""
from __future__ import annotations

import logging
import sys
from pathlib import Path

BACKEND_DIR = Path(__file__).resolve().parents[2] / "backend"
if str(BACKEND_DIR) not in sys.path:
    sys.path.insert(0, str(BACKEND_DIR))

from request_context import RequestContext, request_context_scope
from sql_engine import _heavy_only_tables, _warn_if_heavy_leak, detect_heavy_leak


def test_heavy_only_set_has_heavy_tables_and_excludes_shared():
    ho = _heavy_only_tables()
    for t in ("dim_contract", "fact_project_finance", "dim_project", "dim_business_unit"):
        assert t in ho, f"{t} should be heavy-only"
    # dim_customer exists in the pilot schemas too → genuinely shared, must NOT fire.
    assert "dim_customer" not in ho


def test_detect_heavy_leak_fires_for_nonheavy_heavy_table():
    leaked = detect_heavy_leak(
        "SELECT 1 FROM dim_contract c JOIN fact_project_finance f ON f.contract_id = c.contract_id",
        "mechanical_manufacturing",
    )
    assert leaked == ["dim_contract", "fact_project_finance"]


def test_detect_heavy_leak_silent_for_heavy_tenant():
    # heavy_industry owns these tables — never a leak.
    assert detect_heavy_leak("SELECT 1 FROM dim_contract", "heavy_industry") == []


def test_detect_heavy_leak_silent_for_shared_and_own_tables():
    assert detect_heavy_leak("SELECT 1 FROM dim_customer", "mechanical_manufacturing") == []
    assert detect_heavy_leak("SELECT 1 FROM fact_sales_order", "mechanical_manufacturing") == []
    assert detect_heavy_leak("", "mechanical_manufacturing") == []


def test_warn_if_heavy_leak_logs_for_nonheavy_leak(caplog):
    with request_context_scope(RequestContext(org_id="mechanical_manufacturing")):
        with caplog.at_level(logging.WARNING):
            _warn_if_heavy_leak("SELECT 1 FROM dim_contract")
    msgs = [r.getMessage() for r in caplog.records]
    assert any("heavy_leak" in m and "dim_contract" in m for m in msgs), msgs
    # PII-safe: the raw SQL text must not be logged (only tables + a hash).
    assert all("SELECT 1 FROM dim_contract" not in m for m in msgs)


def test_warn_if_heavy_leak_silent_when_clean(caplog):
    with request_context_scope(RequestContext(org_id="mechanical_manufacturing")):
        with caplog.at_level(logging.WARNING):
            _warn_if_heavy_leak("SELECT 1 FROM fact_sales_order")
    assert not any("heavy_leak" in r.getMessage() for r in caplog.records)


def test_warn_if_heavy_leak_silent_for_heavy_tenant(caplog):
    with request_context_scope(RequestContext(org_id="heavy_industry")):
        with caplog.at_level(logging.WARNING):
            _warn_if_heavy_leak("SELECT 1 FROM dim_contract")
    assert not any("heavy_leak" in r.getMessage() for r in caplog.records)
