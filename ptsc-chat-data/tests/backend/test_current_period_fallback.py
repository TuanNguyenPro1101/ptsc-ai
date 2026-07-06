"""#7: a current-period query ("... tháng này") that is empty on historical
imported data falls back to the latest available period and surfaces a notice
instead of an empty panel. The demo seed is anchored to 2023 (see mock_data),
so the current calendar month is always empty → the fallback is deterministic."""
from __future__ import annotations

import asyncio
import sys
from pathlib import Path

BACKEND_DIR = Path(__file__).resolve().parents[2] / "backend"
if str(BACKEND_DIR) not in sys.path:
    sys.path.insert(0, str(BACKEND_DIR))

import sql_engine
from mock_data import init_db
from sql_engine import _is_current_period_question, _strip_current_period_phrase


def _run(coro):
    return asyncio.run(coro)


def test_detects_current_period_phrases() -> None:
    assert _is_current_period_question("OEE của từng máy trong tháng này")
    assert _is_current_period_question("doanh thu quý này")
    assert _is_current_period_question("kết quả năm nay")
    assert _is_current_period_question("báo cáo hôm nay")
    # NOT current-period: relative window, "latest", past period
    assert not _is_current_period_question("OEE theo máy 6 tháng gần đây")
    assert not _is_current_period_question("tồn kho top 10 SKU hiện tại")
    assert not _is_current_period_question("doanh thu tháng trước")


def test_strips_current_period_phrase_cleanly() -> None:
    assert _strip_current_period_phrase("OEE của từng máy trong tháng này là bao nhiêu?") == (
        "OEE của từng máy là bao nhiêu?"
    )
    assert _strip_current_period_phrase("Doanh thu tháng này theo kênh") == "Doanh thu theo kênh"
    # a stripped question must never equal the original (else no re-run happens)
    q = "sản lượng tháng này"
    assert _strip_current_period_phrase(q) != q


def test_current_period_empty_falls_back_with_notice(tmp_path: Path, monkeypatch) -> None:
    db_path = str(tmp_path / "ptsc_demo.db")
    _run(init_db(db_path))
    # Force the PRIMARY pass to return 0 rows (the real prod symptom on historical data)
    # and let the phrase-stripped fallback recursion run normally — this exercises the
    # real recursion + notice wiring. The primary question ("... tháng này") routes to
    # the LLM SQL path (the current-month temporal isn't deterministic), so stub
    # generate_sql to a valid deterministic SQL — otherwise CI (OPENAI_API_KEY=test-key)
    # 401s. Kept hermetic: no real LLM call. The stripped fallback ("doanh thu theo dự
    # án") is deterministic and returns real rows.
    from cache import cache as _qcache
    _qcache.clear()
    real_exec = sql_engine._execute_sql_query
    real_rp = sql_engine.run_pipeline
    phase = {"in_fallback": False}

    async def exec_wrap(db, sql):
        rows, cols = await real_exec(db, sql)
        return (rows, cols) if phase["in_fallback"] else ([], cols)

    async def rp_wrap(question, *args, **kwargs):
        if kwargs.get("_period_fallback") or (len(args) >= 4 and args[3]):
            phase["in_fallback"] = True
        return await real_rp(question, *args, **kwargs)

    async def fake_generate_sql(_prompt, _payload):
        # A real revenue-by-project query — exec_wrap forces it empty on the primary
        # pass and returns real rows on the fallback recursion. Treated as an external
        # generator (module != "llm") so the plan/intent validation gates are skipped;
        # the real deterministic fallback path is covered by the sibling test below.
        return (
            "SELECT p.project_name, SUM(f.revenue) AS revenue "
            "FROM fact_project_finance f JOIN dim_project p ON p.project_id = f.project_id "
            "GROUP BY p.project_name ORDER BY revenue DESC"
        )

    monkeypatch.setattr(sql_engine, "_execute_sql_query", exec_wrap)
    monkeypatch.setattr(sql_engine, "run_pipeline", rp_wrap)
    monkeypatch.setattr(sql_engine, "generate_sql", fake_generate_sql)

    res = _run(sql_engine.run_pipeline("doanh thu theo dự án tháng này", db_path))
    assert res.get("rows"), "fallback should surface the latest available data, not an empty panel"
    assert res.get("data_period_notice"), "a user-facing notice must be attached on fallback"
    assert "gần nhất" in res["data_period_notice"]


def test_non_current_period_query_has_no_notice(tmp_path: Path) -> None:
    db_path = str(tmp_path / "ptsc_demo.db")
    _run(init_db(db_path))
    res = _run(sql_engine.run_pipeline("doanh thu theo dự án", db_path))
    assert res.get("data_period_notice") is None
