# ruff: noqa: E402
"""Tests for RAG answer synthesis wrapper."""

import sys
from pathlib import Path
from unittest.mock import patch

BACKEND_DIR = Path(__file__).resolve().parents[2] / "backend"
if str(BACKEND_DIR) not in sys.path:
    sys.path.insert(0, str(BACKEND_DIR))

import rag_synthesis


def _hit() -> dict:
    return {
        "title": "Hợp đồng A",
        "page": 2,
        "section": "Điều 4",
        "content": "Thanh toán trong vòng 30 ngày kể từ ngày nghiệm thu.",
    }


def test_synthesis_returns_none_when_disabled(monkeypatch):
    monkeypatch.setattr(rag_synthesis.settings, "RAG_SYNTHESIS_ENABLED", False)

    assert rag_synthesis.synthesize_answer("thanh toán thế nào?", [_hit()]) is None


def test_synthesis_uses_prompt_package_and_timeout(monkeypatch):
    monkeypatch.setattr(rag_synthesis.settings, "RAG_SYNTHESIS_ENABLED", True)
    monkeypatch.setattr(rag_synthesis.settings, "OPENAI_API_KEY", "sk-test")
    monkeypatch.setattr(rag_synthesis.settings, "RAG_SYNTHESIS_MODEL", "gpt-5.4-nano-2026-03-17")
    monkeypatch.setattr(rag_synthesis.settings, "RAG_SYNTHESIS_MAX_TOKENS", 256)
    monkeypatch.setattr(rag_synthesis.settings, "RAG_SYNTHESIS_TIMEOUT_SECONDS", 4.5)

    with patch("rag_synthesis.get_named_cache", return_value=None), \
         patch("rag_synthesis.set_named_cache"), \
         patch("rag_synthesis.generate_text_sync", return_value="Theo Hợp đồng A, thanh toán trong 30 ngày.") as mock_generate:
        answer = rag_synthesis.synthesize_answer("thanh toán thế nào?", [_hit()])

    assert answer == "Theo Hợp đồng A, thanh toán trong 30 ngày."
    call = mock_generate.call_args.kwargs
    assert call["system_prompt"] == rag_synthesis._SYNTHESIS_SYSTEM_PROMPT
    assert call["timeout"] == 4.5
    assert "Hợp đồng A" in call["user_prompt"]


def test_synthesis_rejects_fake_citation(monkeypatch):
    monkeypatch.setattr(rag_synthesis.settings, "RAG_SYNTHESIS_ENABLED", True)
    monkeypatch.setattr(rag_synthesis.settings, "OPENAI_API_KEY", "sk-test")
    monkeypatch.setattr(rag_synthesis.settings, "RAG_SYNTHESIS_MODEL", "gpt-5.4-nano-2026-03-17")
    monkeypatch.setattr(rag_synthesis.settings, "RAG_SYNTHESIS_SOURCE_LIMIT", 4)

    with patch("rag_synthesis.get_named_cache", return_value=None), \
         patch("rag_synthesis.set_named_cache") as mock_set_cache, \
         patch("rag_synthesis.generate_text_sync", return_value="Theo Hợp đồng A, thanh toán trong 30 ngày. [2]"):
        answer = rag_synthesis.synthesize_answer("thanh toán thế nào?", [_hit()])

    assert answer is None
    mock_set_cache.assert_not_called()


def test_synthesis_rejects_fabricated_number(monkeypatch):
    monkeypatch.setattr(rag_synthesis.settings, "RAG_SYNTHESIS_ENABLED", True)
    monkeypatch.setattr(rag_synthesis.settings, "OPENAI_API_KEY", "sk-test")
    monkeypatch.setattr(rag_synthesis.settings, "RAG_SYNTHESIS_MODEL", "gpt-5.4-nano-2026-03-17")
    monkeypatch.setattr(rag_synthesis.settings, "RAG_SYNTHESIS_SOURCE_LIMIT", 4)

    with patch("rag_synthesis.get_named_cache", return_value=None), \
         patch("rag_synthesis.set_named_cache") as mock_set_cache, \
         patch("rag_synthesis.generate_text_sync", return_value="Theo Hợp đồng A, thanh toán trong 45 ngày. [1]"):
        answer = rag_synthesis.synthesize_answer("thanh toán thế nào?", [_hit()])

    assert answer is None
    mock_set_cache.assert_not_called()
