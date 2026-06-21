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
from unittest.mock import patch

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
     "analytics_query", "mixed SQL+RAG: premium fusion route"),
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


def test_llm_intent_classifier_is_not_called_for_clear_analytics(monkeypatch) -> None:
    monkeypatch.setattr(settings, "ENABLE_LLM_INTENT_CLASSIFIER", True)
    with patch("intent_classifier.classify_intent_llm") as mock_classifier:
        decision = classify_request_intent("top 5 dự án theo doanh thu")

    mock_classifier.assert_not_called()
    assert decision.request_intent == "analytics_query"


def test_llm_intent_classifier_is_not_called_for_clear_document_lookup(monkeypatch) -> None:
    monkeypatch.setattr(settings, "ENABLE_LLM_INTENT_CLASSIFIER", True)
    with patch("intent_classifier.classify_intent_llm") as mock_classifier:
        decision = classify_request_intent("điều khoản thanh toán trong hợp đồng là gì")

    mock_classifier.assert_not_called()
    assert decision.request_intent == "document_lookup"


def test_llm_intent_classifier_can_promote_ambiguous_query_to_hybrid(monkeypatch) -> None:
    monkeypatch.setattr(settings, "ENABLE_LLM_INTENT_CLASSIFIER", True)
    monkeypatch.setattr(settings, "LLM_INTENT_CONFIDENCE_THRESHOLD", 0.80)
    with patch(
        "intent_classifier.classify_intent_llm",
        return_value={"intent": "hybrid", "confidence": 0.91, "reason": "needs_sql_and_docs"},
    ):
        decision = classify_request_intent("đợt vừa rồi có gì bất thường trong hoạt động không")

    assert decision.request_intent == "document_lookup"
    assert decision.hybrid_mode is True
    assert decision.secondary_intent == "analytics_query"


def test_mixed_sql_rag_question_routes_to_hybrid_without_legacy_pvn_copy() -> None:
    decision = classify_request_intent(
        "Kết hợp top khách hàng theo doanh thu với điều khoản thanh toán trong báo giá, "
        "rủi ro vận hành/thanh toán cần lưu ý là gì?"
    )
    response = build_direct_response(decision, template_slug="mechanical_manufacturing")

    assert decision.request_intent == "analytics_query"
    assert decision.hybrid_mode is True
    assert decision.secondary_intent == "document_lookup"
    assert decision.blocked is False
    assert "mixed_sql_rag_unsupported" not in decision.reason
    assert "PVN" not in response
    assert "Phase 2" not in response


def test_mechanical_sop_pure_document_question_routes_to_rag() -> None:
    decision = classify_request_intent(
        "Theo SOP bảo trì CNC, khi downtime vượt ngưỡng đỏ thì cần làm gì?",
        template_slug="mechanical_manufacturing",
    )

    assert decision.request_intent == "document_lookup"
    assert decision.hybrid_mode is False


def test_financing_rate_without_document_signal_abstains_gracefully() -> None:
    decision = classify_request_intent(
        "Lãi suất vay vốn hiện tại là bao nhiêu?",
        template_slug="mechanical_manufacturing",
    )

    assert decision.request_intent == "out_of_scope"
    assert decision.reason == "unsupported_financing_terms"
    assert decision.blocked is True


def test_financing_policy_document_signal_still_routes_to_rag() -> None:
    decision = classify_request_intent(
        "Theo chính sách vay vốn nội bộ, lãi suất áp dụng là bao nhiêu?",
        template_slug="mechanical_manufacturing",
    )

    assert decision.request_intent == "document_lookup"
    assert decision.blocked is False


def test_mechanical_spare_parts_catalog_routes_to_rag() -> None:
    decision = classify_request_intent(
        "Nhà cung cấp, lead time và reorder point của Sensor prox M12 trong danh mục phụ tùng là gì?",
        template_slug="mechanical_manufacturing",
    )

    assert decision.request_intent == "document_lookup"
    assert decision.reason == "mechanical_parts_catalog_lookup"
    assert decision.hybrid_mode is False


def test_mechanical_live_inventory_plus_catalog_routes_to_hybrid() -> None:
    decision = classify_request_intent(
        "Sensor prox M12 còn bao nhiêu tồn kho, nhà cung cấp nào và lead time bao lâu?",
        template_slug="mechanical_manufacturing",
    )

    assert decision.request_intent == "analytics_query"
    assert decision.secondary_intent == "document_lookup"
    assert decision.reason == "mechanical_inventory_plus_catalog_hybrid"
    assert decision.hybrid_mode is True


def test_mechanical_live_inventory_without_catalog_stays_sql() -> None:
    decision = classify_request_intent(
        "Sensor prox M12 còn bao nhiêu tồn kho?",
        template_slug="mechanical_manufacturing",
    )

    assert decision.request_intent == "analytics_query"
    assert decision.hybrid_mode is False


def test_mechanical_order_lead_time_stays_sql() -> None:
    decision = classify_request_intent(
        "Lead time đơn hàng thực tế hiện tại là bao nhiêu?",
        template_slug="mechanical_manufacturing",
    )

    assert decision.request_intent == "analytics_query"
    assert decision.hybrid_mode is False


def test_mechanical_sql_plus_sop_question_routes_to_hybrid() -> None:
    decision = classify_request_intent(
        "Dựa trên dữ liệu doanh thu SKU và SOP bảo trì CNC, ORCA nên ưu tiên kiểm soát "
        "sản phẩm/máy nào nếu muốn giảm rủi ro giao hàng?",
        template_slug="mechanical_manufacturing",
    )

    assert decision.request_intent == "analytics_query"
    assert decision.hybrid_mode is True
    assert decision.secondary_intent == "document_lookup"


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


def test_semantic_chunking_keeps_vietnamese_article_boundaries() -> None:
    raw = DocumentChunk(
        content=(
            "Điều 1. Phạm vi áp dụng\nNội dung điều một.\n\n"
            "Điều 2. Thanh toán\nBên mua thanh toán trong 30 ngày.\n\n"
            "Điều 3. Phạt chậm tiến độ\nMức phạt là 2%."
        ),
        section="contract",
    )

    chunks = split_chunks([raw], max_chars=80, overlap=0)

    assert [c.content.splitlines()[0] for c in chunks] == [
        "Điều 1. Phạm vi áp dụng",
        "Điều 2. Thanh toán",
        "Điều 3. Phạt chậm tiến độ",
    ]


def test_pdf_table_formatter_omits_empty_rows() -> None:
    from document_store import _format_pdf_table

    formatted = _format_pdf_table([
        ["Hạng mục", "Đơn giá"],
        ["Máy CNC", "12000000"],
        [None, ""],
    ])

    assert formatted == "Hạng mục | Đơn giá\nMáy CNC | 12000000"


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


def test_rag_response_filters_low_confidence_hits(monkeypatch) -> None:
    from routers._query_pipeline import _build_rag_query_response
    from schemas import QueryRequest, RequestIntentDecision

    monkeypatch.setattr(settings, "RAG_CONFIDENCE_GATE", 0.40)
    req = QueryRequest(question="điều khoản thanh toán?", session_id="sess_gate")
    decision = RequestIntentDecision(
        request_intent="document_lookup",
        confidence=0.85,
        reason="document_lookup_keywords",
        blocked=False,
    )
    response = _build_rag_query_response(
        req,
        decision,
        [
            {
                "doc_id": "doc_low",
                "chunk_id": "chunk_low",
                "title": "Quy chế",
                "doc_type": "policy",
                "source_path": "/docs/policy.md",
                "content": "Không liên quan lắm.",
                "score": 0.22,
                "text_score": 0.0,
                "citation": "Quy chế",
            }
        ],
        latency_ms=10,
        query_id="q_low",
    )

    assert response.rag_hits == []
    assert "Chưa tìm thấy" in (response.direct_response or "")


def test_rag_response_uses_precomputed_synthesis(monkeypatch) -> None:
    from routers._query_pipeline import _build_rag_query_response
    from schemas import QueryRequest, RequestIntentDecision

    monkeypatch.setattr(settings, "RAG_CONFIDENCE_GATE", 0.40)
    req = QueryRequest(question="điều khoản thanh toán?", session_id="sess_synth")
    decision = RequestIntentDecision(
        request_intent="document_lookup",
        confidence=0.85,
        reason="document_lookup_keywords",
        blocked=False,
    )
    hit = {
        "doc_id": "doc_ok",
        "chunk_id": "chunk_ok",
        "title": "Hợp đồng A",
        "doc_type": "contract",
        "source_path": "/docs/contract.md",
        "content": "Thanh toán trong 30 ngày.",
        "score": 0.82,
        "text_score": 0.1,
        "citation": "Hợp đồng A",
    }

    response = _build_rag_query_response(
        req,
        decision,
        [hit],
        latency_ms=10,
        query_id="q_synth",
        synthesized_answer="Hợp đồng A quy định thanh toán trong 30 ngày.",
    )

    assert response.direct_response == "Hợp đồng A quy định thanh toán trong 30 ngày."
    assert len(response.rag_hits) == 1
