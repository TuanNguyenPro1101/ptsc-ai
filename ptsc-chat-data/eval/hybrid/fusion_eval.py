"""Hybrid fusion quality evaluation.

Trust-focused offline eval for SQL+RAG fusion. The goal is not to benchmark
LLM eloquence; it is to fail loud on the pilot blockers:
- fake / out-of-range citations
- fabricated numbers not grounded in SQL or document evidence
- missing SQL authority headline when the question is KPI-shaped
"""

from __future__ import annotations

import sys
import time
from dataclasses import dataclass
from typing import Any
from pathlib import Path

from eval.config import EvalConfig
from eval.runner import EvalResult

PROJECT_ROOT = Path(__file__).resolve().parents[2]
BACKEND_DIR = PROJECT_ROOT / "backend"
if str(BACKEND_DIR) not in sys.path:
    sys.path.insert(0, str(BACKEND_DIR))


@dataclass(frozen=True)
class _FusionEvalCase:
    case_id: str
    question: str
    sql_answer: dict[str, Any]
    rag_answer: dict[str, Any]
    narrative: str
    should_pass: bool


_CASES: tuple[_FusionEvalCase, ...] = (
    _FusionEvalCase(
        case_id="grounded_metric_with_doc_context",
        question="Doanh thu tháng 3 là bao nhiêu và điều khoản thanh toán cần lưu ý là gì?",
        sql_answer={"rows": [{"month": "2026-03", "revenue": 12345}]},
        rag_answer={
            "hits": [
                {
                    "citation": "Hợp đồng A, Điều 4",
                    "content": "Thanh toán trong vòng 30 ngày kể từ ngày nghiệm thu.",
                    "title": "Hợp đồng A",
                }
            ]
        },
        narrative=(
            "Theo dữ liệu SQL, month 2026-03 có revenue = 12345.\n\n"
            "Tài liệu tham khảo nêu điều khoản thanh toán trong vòng 30 ngày. [1]"
        ),
        should_pass=True,
    ),
    _FusionEvalCase(
        case_id="fake_citation_rejected",
        question="Doanh thu tháng 3 là bao nhiêu?",
        sql_answer={"rows": [{"month": "2026-03", "revenue": 12345}]},
        rag_answer={
            "hits": [
                {
                    "citation": "Hợp đồng A, Điều 4",
                    "content": "Thanh toán trong vòng 30 ngày kể từ ngày nghiệm thu.",
                    "title": "Hợp đồng A",
                }
            ]
        },
        narrative="Theo dữ liệu SQL, month 2026-03 có revenue = 12345. Điều khoản thanh toán là 30 ngày. [2]",
        should_pass=False,
    ),
    _FusionEvalCase(
        case_id="fabricated_number_rejected",
        question="Doanh thu tháng 3 là bao nhiêu?",
        sql_answer={"rows": [{"month": "2026-03", "revenue": 12345}]},
        rag_answer={"hits": []},
        narrative="Theo dữ liệu SQL, month 2026-03 có revenue = 99999.",
        should_pass=False,
    ),
)


def run_fusion_eval(config: EvalConfig) -> list[EvalResult]:
    from fusion import _sql_authority_headline
    from rag_grounding import verify_hybrid_answer

    started = time.perf_counter()
    failures: list[dict[str, Any]] = []
    passed = 0

    for case in _CASES:
        check = verify_hybrid_answer(
            case.narrative,
            rag_hits=list(case.rag_answer.get("hits") or []),
            sql_answer=case.sql_answer,
        )
        has_headline = bool(_sql_authority_headline(case.question, case.sql_answer))
        accepted = check.ok and has_headline
        if accepted == case.should_pass:
            passed += 1
            continue
        failures.append(
            {
                "case_id": case.case_id,
                "question": case.question,
                "expected_pass": case.should_pass,
                "accepted": accepted,
                "invalid_citations": check.invalid_citations,
                "unknown_numbers": check.unknown_numbers,
                "headline_present": has_headline,
            }
        )

    total = len(_CASES)
    duration_ms = int((time.perf_counter() - started) * 1000)
    result = EvalResult(
        suite="hybrid",
        template="trust",
        total=total,
        passed=passed,
        failed=total - passed,
        skipped=0,
        duration_ms=duration_ms,
        failures=failures,
    )
    return [result]
