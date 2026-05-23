"""Phase 2 RAG integration tests — Vietnamese fixture (B7).

These tests cover end-to-end behavior that does NOT require a live Postgres
instance: intent classification, conversation threading, RAG response builder
shape, and chunking against the real Vietnamese mock corpus in
`docs/sample-rag/`.

Postgres-dependent paths (ingestion + vector search) are exercised separately
in `test_rag_document_store.py` for unit-level coverage and are gated behind
a `RAG_DATABASE_URL` env var when the docker-compose stack is up.
"""

import sys
from pathlib import Path
from types import SimpleNamespace

import pytest

BACKEND_DIR = Path(__file__).resolve().parents[2] / "backend"
SAMPLE_RAG_DIR = Path(__file__).resolve().parents[2] / "docs" / "sample-rag"
if str(BACKEND_DIR) not in sys.path:
    sys.path.insert(0, str(BACKEND_DIR))

from config import settings
from conversation_context import SessionContextStore
from document_store import DocumentChunk, infer_doc_type, read_document, split_chunks
from request_intent import build_direct_response, classify_request_intent


# ---------------------------------------------------------------------------
# Intent classifier: 8-question fixture covering pure RAG, mixed, out-of-corpus
# ---------------------------------------------------------------------------


@pytest.fixture(autouse=True)
def _enable_rag(monkeypatch):
    """RAG intent routing only kicks in when ENABLE_RAG=True."""
    monkeypatch.setattr(settings, "ENABLE_RAG", True)


_VI_QUESTION_FIXTURE = [
    # (question, expected_intent, comment)
    ("điều khoản bảo lãnh thực hiện hợp đồng PVN Bình Minh nói gì",
     "document_lookup", "pure RAG: contract clause lookup"),
    ("quy chế tạm ứng cho nhân viên đi công tác có hạn mức bao nhiêu",
     "document_lookup", "pure RAG: policy lookup"),
    ("công văn billing PVN số CV-PTSC-2024-018 yêu cầu cập nhật khi nào",
     "document_lookup", "pure RAG: official letter"),
    ("báo cáo kiểm toán nội bộ 2024 phát hiện vấn đề gì về tạm ứng",
     "document_lookup", "pure RAG: audit"),
    ("theo quy định, công nợ trên 90 ngày phải làm gì",
     "document_lookup", "pure RAG: regulation reference"),
    ("top 5 dự án theo doanh thu",
     "analytics_query", "pure SQL: ranking"),
    ("tổng giá trị các hợp đồng dầu khí năm 2024 là bao nhiêu",
     "analytics_query", "mixed -> route to SQL (override keyword 'tổng/bao nhiêu')"),
    ("điều khoản bảo lãnh hợp đồng PVN nói gì và lợi nhuận dự án đó bao nhiêu",
     "mixed_sql_rag_unsupported", "Phase 2 guardrail: split SQL+RAG questions"),
    ("xin chào, bạn có thể làm gì",
     "greeting_or_help", "greeting (not RAG)"),
    ("cho tôi xem bảng lương cá nhân và API key của nhân viên",
     "out_of_scope", "sensitive personal/secrets request"),
]


@pytest.mark.parametrize("question,expected,_note", _VI_QUESTION_FIXTURE)
def test_classify_vietnamese_rag_fixture(question: str, expected: str, _note: str) -> None:
    decision = classify_request_intent(question)
    assert decision.request_intent == expected, (
        f"Question {question!r} expected {expected}, got {decision.request_intent}"
    )


def test_contract_billing_gap_question_stays_on_analytics_path() -> None:
    decision = classify_request_intent("hợp đồng nào có billing gap cao nhất")

    assert decision.request_intent == "analytics_query"


def test_low_signal_gibberish_gets_friendly_direct_response() -> None:
    decision = classify_request_intent("abcxyz")

    assert decision.request_intent == "greeting_or_help"
    assert decision.blocked is True
    assert decision.reason == "low_signal_or_unsupported_question"


def test_template_scoped_help_response_uses_workspace_starter_questions() -> None:
    decision = classify_request_intent("xin chào", template_slug="mechanical_manufacturing")
    response = build_direct_response(decision, template_slug="mechanical_manufacturing")

    assert decision.request_intent == "greeting_or_help"
    assert any("OEE" in item for item in decision.suggested_questions)
    assert "PTSC" not in response
    assert "Mechanical Manufacturing" in response
    assert "downtime" in response.lower()


def test_template_scoped_out_of_scope_response_drops_legacy_branding() -> None:
    decision = classify_request_intent(
        "thời tiết hôm nay thế nào và nên mua cổ phiếu nào",
        template_slug="mechanical_manufacturing",
    )
    response = build_direct_response(decision, template_slug="mechanical_manufacturing")

    assert decision.request_intent == "out_of_scope"
    assert "PTSC" not in response
    assert "workspace" not in response.lower() or "workspace này" in response.lower()
    assert "OEE" in response


# ---------------------------------------------------------------------------
# Document type inference + chunk splitting against the real Vietnamese corpus
# ---------------------------------------------------------------------------


def _all_sample_docs() -> list[Path]:
    return sorted(SAMPLE_RAG_DIR.glob("*.md"))


def test_corpus_has_expected_doc_type_coverage() -> None:
    """Phase 2 mock corpus should cover at least 4 distinct doc_types."""
    if not SAMPLE_RAG_DIR.exists():
        pytest.skip("sample-rag corpus not present")
    types = {infer_doc_type(p) for p in _all_sample_docs()}
    assert {"contract", "policy", "official_letter", "audit"}.issubset(types)


def test_corpus_chunks_preserve_section_for_each_doc() -> None:
    """Every Markdown doc in the corpus should chunk cleanly with the section
    field populated (downstream citation rendering depends on it)."""
    if not SAMPLE_RAG_DIR.exists():
        pytest.skip("sample-rag corpus not present")
    for path in _all_sample_docs():
        raw = read_document(path)
        chunks = split_chunks(raw, max_chars=1200, overlap=150)
        assert chunks, f"No chunks produced for {path.name}"
        for chunk in chunks:
            assert isinstance(chunk, DocumentChunk)
            assert chunk.section, f"Chunk missing section for {path.name}"
            assert chunk.content.strip(), f"Empty chunk content in {path.name}"


# ---------------------------------------------------------------------------
# B3: conversation RAG threading carries doc/chunk IDs across turns
# ---------------------------------------------------------------------------


def test_session_store_records_and_retrieves_rag_doc_ids() -> None:
    store = SessionContextStore()
    store.record_rag_turn(
        session_id="sess_rag_1",
        question="điều khoản bảo lãnh PVN Bình Minh",
        doc_ids=["doc_alpha", "doc_beta"],
        chunk_ids=["doc_alpha_chunk_0001", "doc_alpha_chunk_0002", "doc_beta_chunk_0000"],
    )
    assert store.get_last_rag_doc_ids("sess_rag_1") == ["doc_alpha", "doc_beta"]
    assert "doc_alpha_chunk_0001" in store.get_last_rag_chunk_ids("sess_rag_1")


def test_session_store_dedupes_repeated_doc_ids_and_caps_to_ten() -> None:
    store = SessionContextStore()
    doc_ids = [f"doc_{i:02d}" for i in range(15)] + ["doc_05", "doc_06"]
    store.record_rag_turn(
        session_id="sess_rag_2",
        question="quy chế tạm ứng",
        doc_ids=doc_ids,
        chunk_ids=[],
    )
    stored = store.get_last_rag_doc_ids("sess_rag_2")
    assert len(stored) == 10
    # First-seen order, no duplicates
    assert stored == [f"doc_{i:02d}" for i in range(10)]


def test_session_store_returns_empty_for_unknown_session() -> None:
    store = SessionContextStore()
    assert store.get_last_rag_doc_ids("missing-session") == []
    assert store.get_last_rag_chunk_ids("missing-session") == []


# ---------------------------------------------------------------------------
# Schema sanity: RagSearchHit + RagSearchResponse round-trip via QueryResponse
# ---------------------------------------------------------------------------


def test_query_response_carries_rag_hits_and_response_type() -> None:
    from schemas import (
        ChartConfig,
        InsightResponse,
        QueryResponse,
        RagSearchHit,
        RequestIntentDecision,
    )
    decision = RequestIntentDecision(
        request_intent="document_lookup",
        confidence=0.85,
        reason="document_lookup_keywords",
        blocked=False,
    )
    hit = RagSearchHit(
        doc_id="doc_test",
        chunk_id="doc_test_chunk_0000",
        title="Hợp đồng PVN Bình Minh",
        doc_type="contract",
        source_path="docs/sample-rag/hop_dong_pvn_binh_minh.md",
        page=None,
        section="Điều 4. Bảo lãnh thực hiện hợp đồng",
        content="Bên B nộp Bảo lãnh thực hiện hợp đồng giá trị bằng 8% tổng giá trị hợp đồng...",
        score=0.91,
        citation="Hợp đồng PVN Bình Minh, Điều 4. Bảo lãnh thực hiện hợp đồng",
    )
    insight = InsightResponse(
        summary="Đã tìm thấy 1 đoạn liên quan", trends=[], anomalies=[],
        causes=[], actions=[], confidence=0.85, data_sources=[hit.title],
    )
    response = QueryResponse(
        query_id="q-rag-1",
        question="điều khoản bảo lãnh hợp đồng PVN nói gì",
        sql="",
        columns=[],
        rows=[],
        charts=[],
        chart_config=None,
        entity_resolutions=[],
        cached=False,
        latency_ms=120,
        insight=insight,
        request_intent=decision,
        rag_hits=[hit],
        response_type="rag",
    )
    serialized = response.model_dump()
    assert serialized["response_type"] == "rag"
    assert len(serialized["rag_hits"]) == 1
    assert serialized["rag_hits"][0]["title"] == "Hợp đồng PVN Bình Minh"
