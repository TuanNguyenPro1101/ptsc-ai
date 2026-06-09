import asyncio
import sys
from pathlib import Path

BACKEND_DIR = Path(__file__).resolve().parents[2] / "backend"
if str(BACKEND_DIR) not in sys.path:
    sys.path.insert(0, str(BACKEND_DIR))

import decomposer
import sql_engine
from schemas import QueryPlan


def test_decomposition_failure_falls_back_to_single_hop(monkeypatch, tmp_path: Path) -> None:
    db_path = str(tmp_path / "decomposition_fallback.db")

    async def fake_build_query_plan(_question, _primary_intent, _conversation_context):
        return QueryPlan(
            intent="generic",
            query_mode="generic",
            strategy="llm",
            complexity="hard",
            kpis=["revenue"],
            dimensions=[],
        )

    async def fake_decompose(*_args, **_kwargs):
        raise RuntimeError("forced decomposition failure")

    async def fake_generate_sql(_system_prompt: str, _user_prompt: str) -> str:
        return "SELECT 1 AS value"

    monkeypatch.setattr(sql_engine.settings, "ENABLE_QUERY_DECOMPOSITION", True)
    monkeypatch.setattr(sql_engine.settings, "DATA_CONNECTOR", "sqlite")
    monkeypatch.setattr(sql_engine.settings, "ENABLE_DECISION_LAYER", False)
    monkeypatch.setattr(sql_engine, "build_query_plan", fake_build_query_plan)
    monkeypatch.setattr(sql_engine, "get_current_org_template", lambda: "heavy_industry")
    monkeypatch.setattr(decomposer, "decompose", fake_decompose)
    monkeypatch.setattr(sql_engine, "generate_sql", fake_generate_sql)

    result = asyncio.run(sql_engine.run_pipeline("vì sao doanh thu giảm?", db_path))

    assert result["sql"] == "SELECT 1 AS value LIMIT 100"
    assert result["rows"] == [{"value": 1}]
    assert result["sql_generation_attempts"] == 1
