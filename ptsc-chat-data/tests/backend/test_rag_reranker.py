"""Tests for rag_reranker.py — all using mocked OpenAI, no real API key needed."""
import json
import sys
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import MagicMock, patch

BACKEND_DIR = Path(__file__).resolve().parents[2] / "backend"
if str(BACKEND_DIR) not in sys.path:
    sys.path.insert(0, str(BACKEND_DIR))

import rag_reranker

_PATCH = "rag_reranker._openai.OpenAI"


def _make_hits(n: int, doc_type: str = "contract") -> list[dict]:
    return [
        {
            "chunk_id": f"chunk_{i}",
            "doc_id": f"doc_{i}",
            "title": f"Tài liệu {i}",
            "section": f"Điều {i}",
            "content": f"Nội dung đoạn {i} về hợp đồng và điều khoản thanh toán.",
            "score": round(0.9 - i * 0.1, 2),
            "vector_score": round(0.9 - i * 0.1, 2),
            "text_score": 0.0,
            "citation": f"Tài liệu {i}",
            "doc_type": doc_type,
            "source_path": f"/docs/doc_{i}.md",
            "doc_date": None,
            "page": None,
        }
        for i in range(n)
    ]


def _mock_openai_response(ranked_indices: list[int]):
    choice = SimpleNamespace(message=SimpleNamespace(content=json.dumps(ranked_indices)))
    return SimpleNamespace(choices=[choice])


def test_rerank_reorders_hits_by_llm_response():
    hits = _make_hits(4)
    mock_client = MagicMock()
    mock_client.chat.completions.create.return_value = _mock_openai_response([2, 3, 0, 1])

    with patch("rag_reranker.settings") as mock_settings, patch(_PATCH, return_value=mock_client):
        mock_settings.RAG_RERANKER_ENABLED = True
        mock_settings.RAG_RERANKER_MODEL = "gpt-5.4-nano-2026-03-17"
        mock_settings.RAG_RERANKER_TOP_N = 3
        mock_settings.OPENAI_API_KEY = "sk-test"

        result = rag_reranker.rerank("Điều khoản thanh toán là gì?", hits)

    assert len(result) == 3
    assert result[0]["chunk_id"] == "chunk_2"
    assert result[1]["chunk_id"] == "chunk_3"
    assert result[2]["chunk_id"] == "chunk_0"


def test_rerank_returns_original_when_disabled():
    hits = _make_hits(3)
    with patch("rag_reranker.settings") as mock_settings:
        mock_settings.RAG_RERANKER_ENABLED = False
        mock_settings.RAG_RERANKER_TOP_N = 3

        result = rag_reranker.rerank("câu hỏi", hits)

    assert result == hits


def test_rerank_returns_original_on_llm_failure():
    hits = _make_hits(3)
    mock_client = MagicMock()
    mock_client.chat.completions.create.side_effect = RuntimeError("API unavailable")

    with patch("rag_reranker.settings") as mock_settings, patch(_PATCH, return_value=mock_client):
        mock_settings.RAG_RERANKER_ENABLED = True
        mock_settings.RAG_RERANKER_MODEL = "gpt-5.4-nano-2026-03-17"
        mock_settings.RAG_RERANKER_TOP_N = 3
        mock_settings.OPENAI_API_KEY = "sk-test"

        result = rag_reranker.rerank("câu hỏi", hits)

    assert [h["chunk_id"] for h in result] == ["chunk_0", "chunk_1", "chunk_2"]


def test_rerank_handles_markdown_codeblock_response():
    hits = _make_hits(3)
    raw = "```json\n[1, 0, 2]\n```"
    choice = SimpleNamespace(message=SimpleNamespace(content=raw))
    mock_client = MagicMock()
    mock_client.chat.completions.create.return_value = SimpleNamespace(choices=[choice])

    with patch("rag_reranker.settings") as mock_settings, patch(_PATCH, return_value=mock_client):
        mock_settings.RAG_RERANKER_ENABLED = True
        mock_settings.RAG_RERANKER_MODEL = "gpt-5.4-nano-2026-03-17"
        mock_settings.RAG_RERANKER_TOP_N = 3
        mock_settings.OPENAI_API_KEY = "sk-test"

        result = rag_reranker.rerank("câu hỏi", hits)

    assert result[0]["chunk_id"] == "chunk_1"
    assert result[1]["chunk_id"] == "chunk_0"
    assert result[2]["chunk_id"] == "chunk_2"


def test_rerank_appends_omitted_indices():
    hits = _make_hits(4)
    mock_client = MagicMock()
    mock_client.chat.completions.create.return_value = _mock_openai_response([3, 1])

    with patch("rag_reranker.settings") as mock_settings, patch(_PATCH, return_value=mock_client):
        mock_settings.RAG_RERANKER_ENABLED = True
        mock_settings.RAG_RERANKER_MODEL = "gpt-5.4-nano-2026-03-17"
        mock_settings.RAG_RERANKER_TOP_N = 4
        mock_settings.OPENAI_API_KEY = "sk-test"

        result = rag_reranker.rerank("câu hỏi", hits)

    chunk_ids = [h["chunk_id"] for h in result]
    assert chunk_ids[0] == "chunk_3"
    assert chunk_ids[1] == "chunk_1"
    assert set(chunk_ids) == {"chunk_0", "chunk_1", "chunk_2", "chunk_3"}


def test_rerank_single_hit_skips_llm():
    hits = _make_hits(1)
    with patch("rag_reranker.settings") as mock_settings, patch(_PATCH) as mock_cls:
        mock_settings.RAG_RERANKER_ENABLED = True
        mock_settings.RAG_RERANKER_TOP_N = 3

        result = rag_reranker.rerank("câu hỏi", hits)

    mock_cls.assert_not_called()
    assert result == hits


def test_rerank_prompt_includes_doc_type_and_system_role():
    """Verify system role is sent and doc_type label appears in formatted chunks."""
    hits = _make_hits(2, doc_type="audit")
    mock_client = MagicMock()
    mock_client.chat.completions.create.return_value = _mock_openai_response([0, 1])

    with patch("rag_reranker.settings") as mock_settings, patch(_PATCH, return_value=mock_client):
        mock_settings.RAG_RERANKER_ENABLED = True
        mock_settings.RAG_RERANKER_MODEL = "gpt-5.4-nano-2026-03-17"
        mock_settings.RAG_RERANKER_TOP_N = 2
        mock_settings.OPENAI_API_KEY = "sk-test"

        rag_reranker.rerank("Kiểm toán phát hiện gì?", hits)

    call_kwargs = mock_client.chat.completions.create.call_args
    messages = call_kwargs.kwargs.get("messages") or call_kwargs.args[0] if call_kwargs.args else []
    if not messages:
        messages = call_kwargs[1].get("messages", [])

    roles = [m["role"] for m in messages]
    assert "system" in roles, "system role must be present"

    user_content = next(m["content"] for m in messages if m["role"] == "user")
    assert "Báo cáo kiểm toán" in user_content, "doc_type label must appear in user prompt"
    assert "[0]" in user_content and "[1]" in user_content


def test_rerank_format_chunk_content_length():
    """Each chunk in the prompt should include up to 800 chars of content."""
    long_content = "X" * 1000
    hits = [
        {
            "chunk_id": "c0", "doc_id": "d0", "title": "Doc",
            "section": "S1", "content": long_content, "score": 0.5,
            "vector_score": 0.5, "text_score": 0.0,
            "doc_type": "policy", "source_path": "/doc.md",
            "doc_date": None, "page": None, "citation": "Doc",
        }
    ]
    formatted = rag_reranker._format_chunks(hits)
    # content is truncated to 800 chars
    assert "X" * 800 in formatted
    assert "X" * 801 not in formatted
