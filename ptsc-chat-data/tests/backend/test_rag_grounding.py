"""Trust guards for RAG synthesis and hybrid fusion."""

from __future__ import annotations

import sys
from pathlib import Path

BACKEND_DIR = Path(__file__).resolve().parents[2] / "backend"
if str(BACKEND_DIR) not in sys.path:
    sys.path.insert(0, str(BACKEND_DIR))


def test_verify_rag_answer_accepts_grounded_citation_and_number():
    from rag_grounding import verify_rag_answer

    hits = [
        {
            "title": "Hợp đồng A",
            "citation": "Hợp đồng A, Điều 4",
            "content": "Thanh toán trong vòng 30 ngày kể từ ngày nghiệm thu.",
        }
    ]

    check = verify_rag_answer("Theo Hợp đồng A, thanh toán trong 30 ngày. [1]", hits)

    assert check.ok is True
    assert check.invalid_citations == []
    assert check.unknown_numbers == []


def test_verify_rag_answer_flags_fake_citation_and_number():
    from rag_grounding import verify_rag_answer

    hits = [
        {
            "title": "Hợp đồng A",
            "citation": "Hợp đồng A, Điều 4",
            "content": "Thanh toán trong vòng 30 ngày kể từ ngày nghiệm thu.",
        }
    ]

    check = verify_rag_answer("Theo Hợp đồng A, thanh toán trong 45 ngày. [2]", hits)

    assert check.ok is False
    assert check.invalid_citations == ["2"]
    assert check.unknown_numbers == ["45"]


def test_hybrid_fusion_eval_is_implemented_and_green():
    from eval.config import EvalConfig
    from eval.hybrid.fusion_eval import run_fusion_eval

    results = run_fusion_eval(EvalConfig())

    assert len(results) == 1
    result = results[0]
    assert result.suite == "hybrid"
    assert result.failed == 0
    assert result.passed == result.total
