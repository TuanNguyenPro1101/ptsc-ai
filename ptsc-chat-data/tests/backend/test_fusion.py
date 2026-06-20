# ruff: noqa: E402
"""Tests for backend/fusion.py (C5 hybrid SQL+RAG).

Pure-logic tests only — no LLM calls, no external deps.
"""
import asyncio
import inspect
import sys
from pathlib import Path

BACKEND_DIR = Path(__file__).resolve().parents[2] / "backend"
if str(BACKEND_DIR) not in sys.path:
    sys.path.insert(0, str(BACKEND_DIR))

import fusion as F
from routers import query as query_router
from schemas import QueryRequest, RequestIntentDecision
from semantic import field_label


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


def test_sql_only_degraded_fusion_adds_provenance_and_source_kind() -> None:
    result = F.FusionResult(
        sql_answer={"rows": [{"project_name": "P1", "revenue": 1000}]},
        rag_error="rag_timeout",
        has_result=True,
    )

    fused = F.fuse_responses("doanh thu dự án", result)

    assert fused.source_kind == "sql"
    assert fused.narrative.startswith("Theo dữ liệu SQL:")
    assert "P1" in fused.narrative


def test_rag_only_degraded_fusion_adds_provenance_and_source_kind() -> None:
    result = F.FusionResult(
        rag_answer={"passages": [{"source": "SOP-01", "text": "Quy trình kiểm tra cuối chuyền."}]},
        sql_error="sql_timeout",
        has_result=True,
    )

    fused = F.fuse_responses("quy trình kiểm tra chất lượng", result)

    assert fused.source_kind == "document"
    assert fused.narrative.startswith("Theo tài liệu nội bộ:")
    assert "SOP-01" in fused.narrative


# ---------------------------------------------------------------------------
# Premium tier gate — fused path only, primary SQL/RAG route preserved
# ---------------------------------------------------------------------------

def _hybrid_decision() -> RequestIntentDecision:
    return RequestIntentDecision(
        request_intent="analytics_query",
        confidence=0.86,
        reason="mixed_document_and_analytics_hybrid",
        blocked=False,
        secondary_intent="document_lookup",
        hybrid_mode=True,
        suggested_questions=[],
    )


def test_sql_rag_fusion_gate_keeps_hybrid_for_allowed_tier(monkeypatch) -> None:
    monkeypatch.setattr(
        query_router,
        "resolve_sql_rag_fusion_feature_state",
        lambda *, org_id=None, org=None: {"allowed": True, "enabled": True},
    )
    monkeypatch.setattr(query_router, "get_org", lambda org_id: {"org_id": org_id, "plan": "growth"})

    gated = query_router._apply_sql_rag_fusion_tier_gate(_hybrid_decision(), {"org_id": "growth-org"})

    assert gated.hybrid_mode is True
    assert gated.secondary_intent == "document_lookup"


def test_sql_rag_fusion_gate_preserves_primary_route_for_locked_tier(monkeypatch) -> None:
    monkeypatch.setattr(
        query_router,
        "resolve_sql_rag_fusion_feature_state",
        lambda *, org_id=None, org=None: {
            "allowed": False,
            "enabled": False,
            "locked_reason": "Cần nâng cấp lên Growth.",
        },
    )
    monkeypatch.setattr(query_router, "get_org", lambda org_id: {"org_id": org_id, "plan": "starter"})

    gated = query_router._apply_sql_rag_fusion_tier_gate(_hybrid_decision(), {"org_id": "starter-org"})

    assert gated.request_intent == "analytics_query"
    assert gated.hybrid_mode is False
    assert gated.secondary_intent is None
    assert "sql_rag_fusion_locked" in gated.reason


def test_sql_rag_fusion_gate_is_applied_in_both_query_endpoints() -> None:
    assert "_apply_sql_rag_fusion_tier_gate" in inspect.getsource(query_router.query)
    assert "_apply_sql_rag_fusion_tier_gate" in inspect.getsource(query_router.query_stream)


def test_fusion_guard_preserves_payment_terms_from_rag(monkeypatch) -> None:
    """Regression for R2-2: fusion must not claim payment terms are missing
    when RAG evidence contains the quotation's 40/60/15-day terms.
    """
    from config import settings
    monkeypatch.setattr(settings, "OPENAI_API_KEY", "sk-test-key")
    monkeypatch.setattr(
        F,
        "generate_text_sync",
        lambda **_: "SQL cho thấy Samsung Supplier Center dẫn đầu doanh thu. Tài liệu không có điều khoản thanh toán.",
    )

    result = F.FusionResult(
        sql_answer={"rows": [{"customer": "Samsung Supplier Center", "revenue": 1000}]},
        rag_answer={
            "passages": [
                {
                    "text": "Thanh toán: đặt cọc 40% khi xác nhận PO; 60% còn lại trong vòng 15 ngày sau nghiệm thu.",
                    "source": "Báo giá gia công cơ khí",
                }
            ]
        },
        has_result=True,
    )

    fused = F.fuse_responses(
        "Kết hợp top khách hàng theo doanh thu với điều khoản thanh toán trong báo giá, rủi ro vận hành/thanh toán cần lưu ý là gì?",
        result,
    )

    assert "40%" in fused.narrative
    assert "60%" in fused.narrative
    assert "15 ngày" in fused.narrative


def test_sql_authority_headline_leads_with_question_concern_metric() -> None:
    """Prod blocker: SQL ranked by revenue (Makino top row) but the question is
    about delivery RISK (downtime → AIDA). The authority headline must lead with
    the question's concern metric + the row that maximizes it, so it agrees with
    the narrative's conclusion instead of asserting a revenue lead it contradicts."""
    import fusion as F

    sql = {"rows": [
        {"machine_name": "Makino V33 CNC Mill", "sales_revenue": 136604434, "downtime_hours": 5.83},
        {"machine_name": "AIDA NC1 Press 110T", "sales_revenue": 86536845, "downtime_hours": 19.05},
    ]}
    risk_q = ("Dựa trên dữ liệu doanh thu SKU và SOP bảo trì CNC, ORCA nên ưu tiên "
              "kiểm soát sản phẩm/máy nào nếu muốn giảm rủi ro giao hàng?")
    headline = F._sql_authority_headline(risk_q, sql)
    assert "AIDA NC1 Press 110T" in headline  # the downtime leader
    assert "downtime_hours" not in headline
    assert field_label("downtime_hours") in headline
    assert "Makino" not in headline  # not the revenue leader

    # A pure revenue question still leads with revenue (unchanged behaviour).
    rev = F._sql_authority_headline("Top máy theo doanh thu", sql)
    assert "Makino V33 CNC Mill" in rev
    assert "sales_revenue" not in rev
    assert "doanh thu bán hàng" in rev


def test_fusion_strips_markdown_and_does_not_fabricate_lead(monkeypatch) -> None:
    """The fusion guard strips markdown artifacts and prepends the SQL-authority
    headline, but it must NOT string-replace entity names — a blind swap once
    attributed AIDA's downtime row to Makino (prod E2E blocker). The LLM
    narrative is preserved faithfully; lead consistency is steered by the prompt."""
    from config import settings

    monkeypatch.setattr(settings, "OPENAI_API_KEY", "sk-test-key")
    monkeypatch.setattr(
        F,
        "generate_text_sync",
        lambda **_: (
            "> SQL cho thấy Makino V33 CNC Mill có doanh thu cao nhất.\n"
            "---\n"
            "AIDA NC1 Press 110T có downtime 19.05h theo bảng.\n"
            "Kết luận: ưu tiên Makino V33 CNC Mill (đối tượng dẫn đầu theo doanh thu)."
        ),
    )

    result = F.FusionResult(
        sql_answer={
            "rows": [
                {"machine_name": "Makino V33 CNC Mill", "sales_revenue": 8_070_000_000, "downtime_hours": 5.83},
                {"machine_name": "AIDA NC1 Press 110T", "sales_revenue": 4_000_000_000, "downtime_hours": 19.05},
            ]
        },
        rag_answer={
            "passages": [
                {
                    "source": "SOP bảo trì CNC",
                    "text": "Nếu downtime đỏ, kiểm tra tooling, sensor, spindle load.",
                }
            ]
        },
        has_result=True,
    )

    fused = F.fuse_responses(
        "Dựa trên dữ liệu doanh thu SKU và SOP bảo trì CNC, ORCA nên ưu tiên kiểm soát sản phẩm/máy nào nếu muốn giảm rủi ro giao hàng?",
        result,
    )

    # markdown artifacts stripped + SQL-authority headline prepended
    assert "---" not in fused.narrative
    assert "\n>" not in fused.narrative and not fused.narrative.startswith(">")
    assert "Theo dữ liệu SQL" in fused.narrative.splitlines()[0]
    # NO fabrication: AIDA's own row sentence is preserved verbatim (not swapped
    # to Makino), and Makino stays the lead. Both entities survive faithfully.
    assert "AIDA NC1 Press 110T có downtime 19.05h" in fused.narrative
    assert "Makino V33 CNC Mill" in fused.narrative


def test_web_search_mode_off_hard_blocks_keyword_override(monkeypatch) -> None:
    """Founder decision for R2-6: web_search_mode=off is a hard stop, even
    when the question contains obvious web-search keywords.
    """
    monkeypatch.setattr(
        query_router,
        "resolve_web_search_feature_state",
        lambda *, org_id=None: {"allowed": True, "enabled": True},
    )

    req = QueryRequest(question="tỷ giá hôm nay", session_id="s-web-off", web_search_mode="off")
    decision = RequestIntentDecision(
        request_intent="out_of_scope",
        confidence=0.62,
        reason="keyword_candidate",
        blocked=False,
        suggested_questions=[],
    )

    out = query_router._apply_web_search_intent_override(req, decision, {"org_id": "growth-org"})

    assert out.request_intent == "out_of_scope"
    assert req.web_search_mode == "off"


def test_web_search_mode_off_downgrades_existing_web_fusion_intent(monkeypatch) -> None:
    monkeypatch.setattr(
        query_router,
        "resolve_web_search_feature_state",
        lambda *, org_id=None: {"allowed": True, "enabled": True},
    )
    req = QueryRequest(question="Website công ty có tin gì?", session_id="s-web-off-2", web_search_mode="off")
    decision = RequestIntentDecision(
        request_intent="web_company_fusion",
        confidence=0.9,
        reason="classifier_web",
        blocked=False,
        suggested_questions=[],
    )

    out = query_router._apply_web_search_intent_override(req, decision, {"org_id": "growth-org"})

    assert out.request_intent == "analytics_query"
    assert req.web_search_mode == "off"


def test_sql_authority_headline_surfaces_gross_margin_pct_for_margin_questions() -> None:
    """G3 (Batch 3): margin questions must lead with gross_margin_pct from SQL,
    not incidental revenue. Uses the real _CONCERN_METRIC_HINTS — no stub."""
    import fusion as F

    sql = {"rows": [
        {"customer_name": "Khách hàng A", "sales_revenue": 500_000_000, "gross_margin_pct": 0.32},
        {"customer_name": "Khách hàng B", "sales_revenue": 800_000_000, "gross_margin_pct": 0.18},
    ]}
    margin_q = "Biên lợi nhuận gộp theo khách hàng tháng này là bao nhiêu?"
    headline = F._sql_authority_headline(margin_q, sql)
    # Revenue leader is B, but margin question → should lead with gross_margin_pct leader (A)
    assert "gross_margin_pct" not in headline
    assert field_label("gross_margin_pct") in headline
    assert "Khách hàng A" in headline

    # Revenue question still leads with revenue leader (B)
    rev_q = "Doanh thu theo khách hàng tháng này là bao nhiêu?"
    rev_headline = F._sql_authority_headline(rev_q, sql)
    assert "Khách hàng B" in rev_headline


def test_fusion_falls_back_when_narrative_has_fake_citation(monkeypatch) -> None:
    from config import settings

    monkeypatch.setattr(settings, "OPENAI_API_KEY", "sk-test-key")
    monkeypatch.setattr(
        F,
        "generate_text_sync",
        lambda **_: "Theo dữ liệu SQL, month 2026-03 có revenue = 12345. Điều khoản thanh toán là 30 ngày. [2]",
    )

    result = F.FusionResult(
        sql_answer={"rows": [{"month": "2026-03", "revenue": 12345}]},
        rag_answer={
            "hits": [
                {
                    "citation": "Hợp đồng A, Điều 4",
                    "content": "Thanh toán trong vòng 30 ngày kể từ ngày nghiệm thu.",
                    "title": "Hợp đồng A",
                }
            ],
            "passages": [
                {
                    "source": "Hợp đồng A, Điều 4",
                    "content": "Thanh toán trong vòng 30 ngày kể từ ngày nghiệm thu.",
                }
            ],
        },
        has_result=True,
    )

    fused = F.fuse_responses("Doanh thu tháng 3 là bao nhiêu?", result)

    assert fused.is_fused is False
    assert fused.narrative.startswith("Kết luận:")
    assert "Bằng chứng SQL:" in fused.narrative
    assert "Nguồn:" in fused.narrative


def test_fusion_falls_back_when_narrative_has_unverified_number(monkeypatch) -> None:
    from config import settings

    monkeypatch.setattr(settings, "OPENAI_API_KEY", "sk-test-key")
    monkeypatch.setattr(
        F,
        "generate_text_sync",
        lambda **_: "Theo dữ liệu SQL, month 2026-03 có revenue = 99999. Điều khoản thanh toán là 30 ngày. [1]",
    )

    result = F.FusionResult(
        sql_answer={"rows": [{"month": "2026-03", "revenue": 12345}]},
        rag_answer={
            "hits": [
                {
                    "citation": "Hợp đồng A, Điều 4",
                    "content": "Thanh toán trong vòng 30 ngày kể từ ngày nghiệm thu.",
                    "title": "Hợp đồng A",
                }
            ],
            "passages": [
                {
                    "source": "Hợp đồng A, Điều 4",
                    "content": "Thanh toán trong vòng 30 ngày kể từ ngày nghiệm thu.",
                }
            ],
        },
        has_result=True,
    )

    fused = F.fuse_responses("Doanh thu tháng 3 là bao nhiêu?", result)

    assert fused.is_fused is False
    assert "99999" not in fused.narrative
    assert "12345" in fused.narrative
