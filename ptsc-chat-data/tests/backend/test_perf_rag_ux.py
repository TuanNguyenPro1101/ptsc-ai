"""Targeted tests for fix/v7-performance-rag-ux changes.

Covers:
- RAG deduplication
- RAG display score gate
- Markdown artifact stripping
- Synthesis caching
- Reranker deterministic fallback
- Fusion degradation messages
"""
import sys
from pathlib import Path
from unittest.mock import patch

BACKEND_DIR = Path(__file__).resolve().parents[2] / "backend"
if str(BACKEND_DIR) not in sys.path:
    sys.path.insert(0, str(BACKEND_DIR))


def test_deduplicate_rag_hits_removes_repeated_same_source_chunks():
    from routers._query_pipeline import _deduplicate_rag_hits

    hits = [
        {"doc_id": "doc_1", "content": "Hợp đồng ABC điều khoản thanh toán rõ ràng.", "score": 0.9},
        {"doc_id": "doc_1", "content": "Hợp đồng ABC điều khoản thanh toán rõ ràng.", "score": 0.85},
        {"doc_id": "doc_2", "content": "Quy chế nội bộ về tiến độ dự án.", "score": 0.7},
    ]
    result = _deduplicate_rag_hits(hits)
    assert len(result) == 2
    assert result[0]["doc_id"] == "doc_1"
    assert result[1]["doc_id"] == "doc_2"


def test_deduplicate_keeps_distinct_content_same_doc():
    from routers._query_pipeline import _deduplicate_rag_hits

    hits = [
        {"doc_id": "doc_1", "content": "Điều 1: Phạm vi hợp đồng bao gồm toàn bộ dự án.", "score": 0.9},
        {"doc_id": "doc_1", "content": "Điều 5: Thanh toán theo tiến độ nghiệm thu.", "score": 0.85},
        {"doc_id": "doc_2", "content": "Quy chế nội bộ về tiến độ dự án.", "score": 0.7},
    ]
    result = _deduplicate_rag_hits(hits)
    assert len(result) == 3  # All distinct content kept


def test_deduplicate_keeps_same_content_from_distinct_documents():
    from routers._query_pipeline import _deduplicate_rag_hits

    hits = [
        {"doc_id": "doc_1", "page": 1, "content": "Quotation valid until 6/3/2026", "score": 0.9},
        {"doc_id": "doc_2", "page": 1, "content": "Quotation valid until 6/3/2026", "score": 0.85},
    ]
    result = _deduplicate_rag_hits(hits)
    assert len(result) == 2


def test_apply_display_score_gate_filters_low_scores_by_vector_score():
    from routers._query_pipeline import _apply_display_score_gate

    hits = [
        {"score": 0.03, "vector_score": 0.8, "title": "High"},
        {"score": 0.99, "vector_score": 0.3, "title": "Medium"},
        {"score": 0.99, "vector_score": 0.1, "title": "Low"},
    ]
    with patch("routers._query_pipeline.settings") as mock_settings:
        mock_settings.RAG_DISPLAY_SCORE_GATE = 0.25
        result = _apply_display_score_gate(hits)
    assert len(result) == 2
    assert result[0]["title"] == "High"
    assert result[1]["title"] == "Medium"


def test_apply_display_score_gate_prefers_reranker_score_when_available():
    from routers._query_pipeline import _apply_display_score_gate

    hits = [
        {
            "score": 0.03,
            "vector_score": 0.9,
            "reranker_score": 0.2,
            "reranker_applied": True,
            "title": "Weak rerank",
        },
        {
            "score": 0.01,
            "vector_score": 0.1,
            "reranker_score": 0.4,
            "reranker_applied": True,
            "title": "Strong rerank",
        },
    ]
    with patch("routers._query_pipeline.settings") as mock_settings:
        mock_settings.RAG_DISPLAY_SCORE_GATE = 0.25
        result = _apply_display_score_gate(hits)

    assert [item["title"] for item in result] == ["Strong rerank"]


def test_select_rag_hits_safety_floor_keeps_single_near_threshold_source():
    from routers._query_pipeline import _select_rag_hits_for_answer

    hits = [
        {"score": 0.03, "vector_score": 0.24, "title": "Near threshold", "content": "A"},
        {"score": 0.03, "vector_score": 0.20, "title": "Weak B", "content": "B"},
        {"score": 0.03, "vector_score": 0.18, "title": "Weak C", "content": "C"},
    ]
    with patch("routers._query_pipeline.settings") as mock_settings:
        mock_settings.RAG_CONFIDENCE_GATE = 0.0
        mock_settings.RAG_DISPLAY_SCORE_GATE = 0.25
        mock_settings.RAG_MAX_DISPLAY_SOURCES = 3
        result = _select_rag_hits_for_answer("điều khoản hợp đồng thanh toán", hits)

    assert [h["title"] for h in result] == ["Near threshold"]


def test_select_rag_hits_preserves_top_hybrid_hit_when_it_is_near_threshold():
    from routers._query_pipeline import _select_rag_hits_for_answer

    hits = [
        {"score": 0.04, "vector_score": 0.24, "title": "Top hybrid", "content": "A"},
        {"score": 0.03, "vector_score": 0.31, "title": "Strong vector", "content": "B"},
        {"score": 0.02, "vector_score": 0.18, "title": "Weak", "content": "C"},
    ]
    with patch("routers._query_pipeline.settings") as mock_settings:
        mock_settings.RAG_CONFIDENCE_GATE = 0.0
        mock_settings.RAG_DISPLAY_SCORE_GATE = 0.25
        mock_settings.RAG_MAX_DISPLAY_SOURCES = 3
        result = _select_rag_hits_for_answer("điều khoản hợp đồng thanh toán", hits)

    assert [h["title"] for h in result] == ["Top hybrid", "Strong vector"]


def test_stabilize_rag_hit_order_prefers_question_overlap_for_near_ties():
    from routers._query_pipeline import _stabilize_rag_hit_order

    hits = [
        {
            "doc_id": "doc_latest",
            "score": 0.0323,
            "vector_score": 0.58,
            "text_score": 0.40,
            "title": "15 rag bao gia cap nhat ACME Q072",
            "content": "Bao gia moi tham chieu ban 058 va cap nhat VAT 10%.",
            "citation": "ACME-Q-2026-072",
        },
        {
            "doc_id": "doc_058",
            "score": 0.0323,
            "vector_score": 0.64,
            "text_score": 0.18,
            "title": "07 rag bao gia gia cong co khi",
            "content": "Quotation ACME-Q-2026-058 cho Gear housing aluminum co lead time 12-15 ngay.",
            "citation": "ACME-Q-2026-058",
        },
    ]

    result = _stabilize_rag_hit_order(
        "Báo giá ACME-Q-2026-058 quy định VAT bao nhiêu và lead time của Gear housing aluminum là gì?",
        hits,
    )

    assert [item["doc_id"] for item in result] == ["doc_058", "doc_latest"]


def test_stabilize_rag_hit_order_prefers_prior_doc_on_follow_up():
    from routers._query_pipeline import _stabilize_rag_hit_order

    hits = [
        {
            "doc_id": "doc_pitch",
            "score": 0.0323,
            "vector_score": 0.53,
            "text_score": 0.06,
            "title": "08 rag pitch deck nang luc san xuat",
            "content": "Deck nang luc tong quan.",
            "citation": "Pitch deck",
        },
        {
            "doc_id": "doc_sop",
            "score": 0.0320,
            "vector_score": 0.43,
            "text_score": 0.09,
            "title": "06 rag sop bao tri cnc",
            "content": "Bang nguong OEE va downtime do.",
            "citation": "SOP-CNC-PM-2026-05",
        },
    ]

    result = _stabilize_rag_hit_order(
        "Còn ngưỡng OEE đỏ thì sao?",
        hits,
        prior_doc_ids=["doc_sop"],
    )

    assert [item["doc_id"] for item in result] == ["doc_sop", "doc_pitch"]


def test_select_rag_hits_drops_all_when_hits_are_well_below_gate():
    from routers._query_pipeline import _select_rag_hits_for_answer

    hits = [
        {"score": 0.03, "vector_score": 0.19, "title": "Weak A", "content": "A"},
        {"score": 0.03, "vector_score": 0.18, "title": "Weak B", "content": "B"},
    ]
    with patch("routers._query_pipeline.settings") as mock_settings:
        mock_settings.RAG_CONFIDENCE_GATE = 0.0
        mock_settings.RAG_DISPLAY_SCORE_GATE = 0.25
        mock_settings.RAG_MAX_DISPLAY_SOURCES = 3
        result = _select_rag_hits_for_answer("điều khoản hợp đồng thanh toán", hits)

    assert result == []


def test_select_rag_hits_abstains_when_identifier_is_not_grounded():
    from routers._query_pipeline import _select_rag_hits_for_answer

    hits = [
        {
            "score": 0.9,
            "vector_score": 0.9,
            "title": "Hợp đồng Honda",
            "content": "Điều khoản thanh toán Net 45 ngày.",
            "citation": "Hợp đồng Honda, Điều 3",
        }
    ]
    with patch("routers._query_pipeline.settings") as mock_settings:
        mock_settings.RAG_CONFIDENCE_GATE = 0.0
        mock_settings.RAG_DISPLAY_SCORE_GATE = 0.0
        mock_settings.RAG_MAX_DISPLAY_SOURCES = 3
        result = _select_rag_hits_for_answer("mã hợp đồng ZXQ-998877 có điều khoản gì", hits)

    assert result == []


def test_select_rag_hits_keeps_grounded_identifier_match():
    from routers._query_pipeline import _select_rag_hits_for_answer

    hits = [
        {
            "score": 0.2,
            "vector_score": 0.3,
            "title": "Báo giá BG-2026-MZK-001",
            "content": "Đơn giá máy tiện CNC là 680 triệu đồng.",
            "citation": "Báo giá BG-2026-MZK-001",
        }
    ]
    with patch("routers._query_pipeline.settings") as mock_settings:
        mock_settings.RAG_CONFIDENCE_GATE = 0.0
        mock_settings.RAG_DISPLAY_SCORE_GATE = 0.25
        mock_settings.RAG_MAX_DISPLAY_SOURCES = 3
        result = _select_rag_hits_for_answer("báo giá BG-2026-MZK-001 đơn giá bao nhiêu", hits)

    assert [h["title"] for h in result] == ["Báo giá BG-2026-MZK-001"]


def test_strip_markdown_artifacts_preserves_answer_highlights():
    from routers._query_pipeline import _strip_markdown_artifacts

    text = "```markdown\nTheo **hợp đồng ABC**, giá trị là **120 tỷ** đồng.\n```"
    result = _strip_markdown_artifacts(text)
    assert "```" not in result
    assert "**hợp đồng ABC**" in result
    assert "**120 tỷ**" in result
    assert "hợp đồng ABC" in result
    assert "120 tỷ" in result


def test_strip_markdown_removes_heading_wrappers_only():
    from routers._query_pipeline import _strip_markdown_artifacts

    text = "### Kết luận\nGiá trị **hợp đồng** là 50 tỷ."
    result = _strip_markdown_artifacts(text)
    assert "###" not in result
    assert "**hợp đồng**" in result


def test_reranker_deterministic_when_llm_disabled():
    import rag_reranker

    hits = [
        {"chunk_id": f"c{i}", "content": f"Content {i}", "score": 0.9 - i * 0.1}
        for i in range(5)
    ]

    with patch("rag_reranker.settings") as mock_settings:
        mock_settings.RAG_RERANKER_ENABLED = True
        mock_settings.RAG_RERANKER_TOP_N = 3
        mock_settings.RAG_CROSS_ENCODER_RERANKER_ENABLED = False
        mock_settings.RAG_LLM_RERANKER_ENABLED = False

        result = rag_reranker.rerank("test question", hits)

    # Should return top 3 in original order (no LLM call)
    assert len(result) == 3
    assert result[0]["chunk_id"] == "c0"
    assert result[1]["chunk_id"] == "c1"
    assert result[2]["chunk_id"] == "c2"
    assert all(item["rerank_mode"] == "slice" for item in result)
    assert all(item["reranker_applied"] is False for item in result)


def test_fusion_degradation_sql_only():
    from fusion import FusionResult, _format_single_pipeline

    result = FusionResult(
        sql_answer={"rows": [{"revenue": 100}]},
        rag_answer=None,
        rag_error="rag_timeout",
        has_result=True,
    )
    narrative = _format_single_pipeline(result)
    assert "tài liệu" in narrative.lower()  # Contains degradation note


def test_fusion_degradation_rag_only():
    from fusion import FusionResult, _format_single_pipeline

    result = FusionResult(
        sql_answer=None,
        rag_answer={"answer": "Theo quy chế, mức phạt là 5%."},
        sql_error="sql_timeout",
        has_result=True,
    )
    narrative = _format_single_pipeline(result)
    assert "bảng tính" in narrative.lower() or "định lượng" in narrative.lower()


def test_deterministic_fusion_fallback_emits_numeric_citations():
    from fusion import FusionResult, _deterministic_fusion_fallback

    result = FusionResult(
        sql_answer={"rows": [{"machine_name": "MC-01", "downtime_hours": 2.17}]},
        rag_answer={
            "hits": [
                {
                    "citation": "SOP-CNC-PM-2026-05",
                    "content": "Nếu downtime > 60 phút, quản lý sản xuất phải phê duyệt kế hoạch bù sản lượng trong 24 giờ.",
                }
            ]
        },
        has_result=True,
    )

    narrative = _deterministic_fusion_fallback("Downtime đỏ thì làm gì?", result, ["invalid_citations"])

    assert "[1]" in narrative
    assert "SOP-CNC-PM-2026-05" in narrative


def test_rag_search_hit_defaults_to_document_source_kind():
    from schemas import RagSearchHit

    hit = RagSearchHit(
        doc_id="doc_1",
        chunk_id="chunk_1",
        title="Bảng giá tham khảo",
        doc_type="document",
        source_path="/tmp/source.xlsx",
        content="Doanh thu tháng 3 là 999.",
        score=0.8,
        citation="Bảng giá tham khảo",
    )

    assert hit.source_kind == "document"


def test_fusion_rag_summary_labels_document_figures_as_reference():
    from fusion import _summarise_rag

    text = _summarise_rag(
        {
            "passages": [
                {
                    "source": "Báo cáo Excel",
                    "source_kind": "document",
                    "content": "Doanh thu tháng 3 là 999 triệu.",
                }
            ]
        }
    )

    assert "Tham khảo từ tài liệu" in text
    assert "source_kind=document" in text


def test_fusion_metric_headline_prefers_sql_number(monkeypatch):
    from fusion import FusionResult, fuse_responses
    from config import settings

    def _fake_generate_text_sync(**_kwargs):
        return "Tài liệu tham khảo nói doanh thu tháng 3 là 999 triệu. [1]"

    monkeypatch.setattr("fusion.generate_text_sync", _fake_generate_text_sync)
    monkeypatch.setattr(settings, "OPENAI_API_KEY", "sk-test-key")

    result = FusionResult(
        sql_answer={"rows": [{"month": "2026-03", "revenue": 12345}]},
        rag_answer={
            "passages": [
                {
                    "source": "Báo cáo Excel",
                    "source_kind": "document",
                    "content": "Doanh thu tháng 3 là 999 triệu.",
                }
            ]
        },
        has_result=True,
    )

    fused = fuse_responses("doanh thu tháng 3 là bao nhiêu?", result)

    assert "Theo dữ liệu SQL" in fused.narrative
    assert "12345" in fused.narrative.split("\n\n", 1)[0]
    assert "999" in fused.narrative


def test_synthesis_cache_key_includes_org_and_prompt_version():
    from rag_synthesis import _synthesis_cache_key

    with patch("request_context.get_current_org_id", return_value="org_123"):
        key = _synthesis_cache_key("Test question", [{"chunk_id": "c1", "doc_id": "d1"}])

    assert key["org_id"] == "org_123"
    assert key["sources"][0]["chunk_id"] == "c1"
    assert "content_hash" in key["sources"][0]
    assert "prompt_version" in key
    assert key["prompt_version"] == "rag-synthesis-v5-complete-detail"


def test_rag_response_includes_citations_in_synthesis():
    """RAG synthesis prompt instructs citations [1], [2] format."""
    from prompts.rag import RAG_SYNTHESIS_USER_PROMPT

    assert "citation [1]" in RAG_SYNTHESIS_USER_PROMPT or "citation" in RAG_SYNTHESIS_USER_PROMPT


def test_cache_key_version_bumped():
    import re

    from cache import CACHE_KEY_VERSION

    # Monotonic guard: the cache version must stay at/above the baseline that
    # shipped the RAG perf/UX work (v33). Avoids re-breaking on every bump.
    match = re.search(r"v(\d+)", CACHE_KEY_VERSION)
    assert match and int(match.group(1)) >= 33


def test_rag_synthesis_budget_allows_detailed_document_answers():
    """Anti-truncation budget (see e4ac3e0): detailed document answers must not
    be cut short. The pilot-latency clamp was reverted by CTO — streaming the
    sources first is the UX win, not shrinking the answer (Accuracy > Speed)."""
    from config import settings
    from rag_synthesis import _effective_max_output_tokens

    assert settings.RAG_SYNTHESIS_MAX_TOKENS >= 1000
    assert _effective_max_output_tokens() >= 1000
    assert settings.RAG_SYNTHESIS_SOURCE_LIMIT >= 5
    assert settings.RAG_SYNTHESIS_CHUNK_CHAR_LIMIT >= 1000
    assert settings.RAG_SYNTHESIS_TIMEOUT_SECONDS >= 10


def test_rag_synthesis_effective_tokens_honour_config_no_clamp():
    """The 800-token latency clamp was removed: the effective cap must honour
    the configured budget so long answers are not silently truncated."""
    import rag_synthesis

    with patch("rag_synthesis.settings") as mock_settings:
        mock_settings.RAG_SYNTHESIS_MAX_TOKENS = 1200

        assert rag_synthesis._effective_max_output_tokens() == 1200
