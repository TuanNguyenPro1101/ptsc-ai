from __future__ import annotations

import asyncio
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT / "backend"))


def test_chart_drill_warns_on_heavy_leak_sql(monkeypatch) -> None:
    import chart_drill

    warned: list[str] = []

    async def fake_pipeline(**_kwargs):
        return {
            "sql": "SELECT 1 FROM dim_contract",
            "columns": ["value"],
            "rows": [{"value": 1}],
            "ast_enforced": True,
            "self_verify_passed": True,
        }

    class _Art:
        id = "art-heavy"

    monkeypatch.setattr(chart_drill.settings, "CHART_DRILL_ENABLED", True)
    monkeypatch.setattr("sql_engine.run_pipeline", fake_pipeline)
    monkeypatch.setattr("sql_engine._warn_if_heavy_leak", warned.append)
    monkeypatch.setattr("artifact_store.create_artifact", lambda **_kwargs: _Art())

    result = asyncio.run(
        chart_drill.execute_drill(
            parent_query_id="p1",
            parent_question="Doanh thu theo đơn vị",
            dimension="business_unit",
            value="Offshore",
            date_from=None,
            date_to=None,
            target_grain=None,
            db_path=":memory:",
            access_context={"org_id": "mechanical_manufacturing"},
            session_id="s1",
        )
    )

    assert result["sql"] == "SELECT 1 FROM dim_contract"
    assert warned == ["SELECT 1 FROM dim_contract"]


def test_briefing_fetch_scalar_warns_on_heavy_leak_sql(monkeypatch) -> None:
    import briefing_engine

    warned: list[str] = []

    monkeypatch.setattr(
        briefing_engine,
        "_apply_row_level_filters",
        lambda sql, access_context: (sql, access_context),
    )

    async def fake_execute(_db_path: str, sql: str):
        return ([{"value": 1}], ["value"])

    monkeypatch.setattr(briefing_engine, "_execute_sql_query", fake_execute)
    monkeypatch.setattr(briefing_engine, "_warn_if_heavy_leak", warned.append)

    value, row_count, contributing_count = asyncio.run(
        briefing_engine._fetch_scalar(
            ":memory:",
            "SELECT 1 FROM dim_contract",
            {"org_id": "mechanical_manufacturing"},
        )
    )

    assert value == 1
    assert row_count == 1
    assert contributing_count == 0
    assert warned == ["SELECT 1 FROM dim_contract"]
