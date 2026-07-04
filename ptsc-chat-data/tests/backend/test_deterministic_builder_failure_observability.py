"""Fail-loud net, Class B — the runtime complement to the CI PG-exec sweep.

When a DETERMINISTIC builder emits SQL that raises a schema/dialect error at
execution (the #4 "DIO ORDER-BY alias" class: SQLite-valid / Postgres-invalid),
the pipeline degrades to the LLM path. That degradation used to be SILENT — only a
buried `schema_mismatch` in correction_reasons — so #4 was found by manual smoke
weeks later. `_warn_if_deterministic_builder_failed` now fires a loud Sentry/log
signal the moment it happens on prod, mirroring `_warn_if_heavy_leak`.

These tests pin: (1) the signal fires + never raises, (2) a builder failure fires it
while the LLM fallback still returns rows (behaviour preserved), (3) an LLM-path
failure does NOT fire it (no false positives on normal self-correction)."""
from __future__ import annotations

import asyncio
import logging
import sys
from pathlib import Path
from unittest.mock import patch

BACKEND_DIR = Path(__file__).resolve().parents[2] / "backend"
if str(BACKEND_DIR) not in sys.path:
    sys.path.insert(0, str(BACKEND_DIR))

import sql_engine
from request_context import RequestContext, request_context_scope


def _run(coro):
    return asyncio.run(coro)


def _mech_ctx():
    org_id = "failnet-mech"
    return (
        patch(
            "org_store.get_org",
            return_value={"org_id": org_id, "industry": "mechanical_manufacturing", "plan": "growth"},
        ),
        request_context_scope(RequestContext(org_id=org_id)),
    )


_SCHEMA_MISMATCH = ValueError(
    'SQL không tương thích schema hiện tại: column "inventory_days" does not exist'
)


def _neutralize_fallback_gates(monkeypatch) -> None:
    """Silence the fragile validation gates that sit between the failed builder SQL
    and the LLM fallback, so the test isolates the attribution logic itself."""

    async def fake_gen(_prompt, _payload):
        return "SELECT product_name, 12 AS inventory_days FROM dim_product LIMIT 10"

    # __module__ MUST stay "llm" — run_pipeline flips strategy to "llm" when the
    # generator isn't the real llm module (uses_external_sql_generator), which would
    # defeat the deterministic-path setup.
    fake_gen.__module__ = "llm"

    async def passthrough_enrich(_db, rows, _cols):
        return rows

    monkeypatch.setattr(sql_engine, "generate_sql", fake_gen)
    monkeypatch.setattr(sql_engine, "validate_sql_or_raise", lambda sql, strategy=None: sql)
    monkeypatch.setattr(sql_engine, "_sql_matches_intent", lambda *a, **k: True)
    monkeypatch.setattr(sql_engine, "_sql_matches_followup_context", lambda *a, **k: True)
    monkeypatch.setattr(sql_engine, "_validate_sql_result_against_plan", lambda *a, **k: [])
    monkeypatch.setattr(sql_engine, "_enrich_rows_with_memory_ids", passthrough_enrich)
    monkeypatch.setattr(sql_engine.settings, "SELF_VERIFY_ENABLED", False)


def test_helper_fires_loud_and_never_raises(caplog) -> None:
    with caplog.at_level(logging.WARNING):
        # Must not raise even if org context / sentry are unavailable.
        sql_engine._warn_if_deterministic_builder_failed(
            "SELECT ... ORDER BY inventory_days DESC", _SCHEMA_MISMATCH
        )
    assert any("deterministic_builder_failed" in r.getMessage() for r in caplog.records)


def test_builder_failure_fires_signal_and_still_falls_back(monkeypatch) -> None:
    from cache import cache as _qcache
    _qcache.clear()

    warned: list[str] = []
    monkeypatch.setattr(
        sql_engine,
        "_warn_if_deterministic_builder_failed",
        lambda sql, err: warned.append(sql),
    )

    # Force the deterministic branch to run; the REAL DIO builder produces the SQL.
    real_bqp = sql_engine.build_query_plan

    async def force_deterministic(*args, **kwargs):
        plan = await real_bqp(*args, **kwargs)
        plan.strategy = "deterministic"
        return plan

    monkeypatch.setattr(sql_engine, "build_query_plan", force_deterministic)

    calls = {"n": 0}

    async def exec_wrap(_db, _sql):
        calls["n"] += 1
        if calls["n"] == 1:
            raise _SCHEMA_MISMATCH  # the builder SQL fails on the "prod dialect"
        return ([{"product_name": "SKU-1", "inventory_days": 12}], ["product_name", "inventory_days"])

    monkeypatch.setattr(sql_engine, "_execute_sql_query", exec_wrap)
    _neutralize_fallback_gates(monkeypatch)

    p, scope = _mech_ctx()
    with p, scope:
        res = _run(sql_engine.run_pipeline("Số ngày tồn kho của top 10 SKU", ":memory:"))

    assert warned, "a deterministic builder schema-mismatch must fire the loud signal"
    assert "inventory_days" in warned[0], "the signal carries the builder SQL that failed"
    assert res.get("rows"), "the LLM fallback still returns rows — behaviour is preserved"
    assert "schema_mismatch" in (res.get("correction_reasons") or [])


def test_llm_path_failure_does_not_fire_signal(monkeypatch) -> None:
    """A schema-mismatch on LLM-generated SQL (no builder involved) must NOT fire the
    signal — otherwise every normal self-correction would false-page."""
    from cache import cache as _qcache
    _qcache.clear()

    warned: list[str] = []
    monkeypatch.setattr(
        sql_engine,
        "_warn_if_deterministic_builder_failed",
        lambda sql, err: warned.append(sql),
    )

    # Force the LLM path: no deterministic builder SQL is ever captured.
    real_bqp = sql_engine.build_query_plan

    async def force_llm(*args, **kwargs):
        plan = await real_bqp(*args, **kwargs)
        plan.strategy = "llm"
        return plan

    monkeypatch.setattr(sql_engine, "build_query_plan", force_llm)

    calls = {"n": 0}

    async def exec_wrap(_db, _sql):
        calls["n"] += 1
        if calls["n"] == 1:
            raise _SCHEMA_MISMATCH
        return ([{"product_name": "SKU-1", "inventory_days": 12}], ["product_name", "inventory_days"])

    monkeypatch.setattr(sql_engine, "_execute_sql_query", exec_wrap)
    _neutralize_fallback_gates(monkeypatch)

    p, scope = _mech_ctx()
    with p, scope:
        res = _run(sql_engine.run_pipeline("phân tích doanh thu theo nhóm khách hàng", ":memory:"))

    assert not warned, "an LLM-path schema-mismatch must NOT fire the builder signal"
    assert res.get("rows"), "the LLM correction still returns rows"
