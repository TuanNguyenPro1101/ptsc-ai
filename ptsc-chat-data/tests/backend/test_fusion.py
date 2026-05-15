"""Tests for backend/fusion.py (C5 hybrid SQL+RAG).

Pure-logic tests only — no LLM calls, no external deps.
"""
import asyncio
import sys
from pathlib import Path

import pytest

BACKEND_DIR = Path(__file__).resolve().parents[2] / "backend"
if str(BACKEND_DIR) not in sys.path:
    sys.path.insert(0, str(BACKEND_DIR))

import fusion as F


# ---------------------------------------------------------------------------
# C5.1 — detect_hybrid_intent
# ---------------------------------------------------------------------------

class TestDetectHybridIntent:
    def test_both_high_triggers_hybrid(self):
        assert F.detect_hybrid_intent(sql_confidence=0.7, rag_confidence=0.5)

    def test_both_low_no_hybrid(self):
        assert not F.detect_hybrid_intent(sql_confidence=0.1, rag_confidence=0.1)

    def test_explicit_hybrid_intent(self):
        assert F.detect_hybrid_intent(0.0, 0.0, primary_intent="hybrid")

    def test_small_gap_triggers_hybrid(self):
        # gap = 0.05 < threshold 0.15 → hybrid even if both moderate
        assert F.detect_hybrid_intent(sql_confidence=0.5, rag_confidence=0.45)

    def test_large_gap_sql_dominant_no_hybrid(self):
        # sql=0.9, rag=0.05 → gap 0.85, rag below threshold → no hybrid
        assert not F.detect_hybrid_intent(sql_confidence=0.9, rag_confidence=0.05)

    def test_large_gap_rag_dominant_no_hybrid(self):
        assert not F.detect_hybrid_intent(sql_confidence=0.05, rag_confidence=0.9)


# ---------------------------------------------------------------------------
# C5.2 — run_hybrid_pipelines
# ---------------------------------------------------------------------------

class TestRunHybridPipelines:
    def _run(self, coro):
        return asyncio.run(coro)

    def test_both_succeed(self):
        async def sql_ok(q): return {"rows": [{"revenue": 100}]}
        async def rag_ok(q): return {"passages": [{"text": "điều khoản X", "source": "HĐ-01"}]}

        result = self._run(F.run_hybrid_pipelines("test", sql_runner=sql_ok, rag_runner=rag_ok))
        assert result.has_result
        assert result.sql_answer == {"rows": [{"revenue": 100}]}
        assert result.rag_answer is not None
        assert result.sql_error == ""
        assert result.rag_error == ""

    def test_sql_timeout_rag_succeeds(self):
        async def sql_slow(q):
            await asyncio.sleep(5)
            return {"rows": []}
        async def rag_ok(q): return {"answer": "tài liệu OK"}

        result = self._run(F.run_hybrid_pipelines(
            "test", sql_runner=sql_slow, rag_runner=rag_ok, sql_timeout=0.05
        ))
        assert "timeout" in result.sql_error
        assert result.rag_answer == {"answer": "tài liệu OK"}
        assert result.has_result  # RAG succeeded

    def test_rag_timeout_sql_succeeds(self):
        async def sql_ok(q): return {"rows": [{"n": 1}]}
        async def rag_slow(q):
            await asyncio.sleep(5)
            return {}

        result = self._run(F.run_hybrid_pipelines(
            "test", sql_runner=sql_ok, rag_runner=rag_slow, rag_timeout=0.05
        ))
        assert "timeout" in result.rag_error
        assert result.sql_answer == {"rows": [{"n": 1}]}
        assert result.has_result

    def test_both_fail_no_result(self):
        async def sql_err(q): raise RuntimeError("db down")
        async def rag_err(q): raise RuntimeError("index unavailable")

        result = self._run(F.run_hybrid_pipelines("test", sql_runner=sql_err, rag_runner=rag_err))
        assert not result.has_result
        assert result.sql_error
        assert result.rag_error


# ---------------------------------------------------------------------------
# Helpers — _summarise_sql / _summarise_rag
# ---------------------------------------------------------------------------

class TestSummaryHelpers:
    def test_summarise_sql_rows(self):
        answer = {"rows": [{"project": "Alpha", "revenue": 1000}, {"project": "Beta", "revenue": 800}]}
        text = F._summarise_sql(answer)
        assert "Alpha" in text
        assert "revenue" in text

    def test_summarise_sql_empty(self):
        assert F._summarise_sql({}) == "(không có kết quả)"

    def test_summarise_rag_passages(self):
        answer = {"passages": [{"text": "điều khoản thanh toán net 60", "source": "HĐ-BM"}]}
        text = F._summarise_rag(answer)
        assert "HĐ-BM" in text
        assert "net 60" in text

    def test_summarise_rag_answer_fallback(self):
        answer = {"answer": "Quy định này áp dụng từ 01/01/2024"}
        text = F._summarise_rag(answer)
        assert "2024" in text

    def test_summarise_rag_empty(self):
        assert F._summarise_rag({}) == "(không có tài liệu liên quan)"
