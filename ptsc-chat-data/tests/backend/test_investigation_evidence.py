"""Tests for agents/investigation_evidence — classification, non-causal language, no fabrication.

No DB, no network: fake driver objects, fake DataIssue dicts, fake rag_search.
"""

import sys
from dataclasses import dataclass
from pathlib import Path

# Import the module under test top-level (mirrors how agents/*.py import siblings).
AGENTS_DIR = Path(__file__).resolve().parents[2] / "backend" / "agents"
if str(AGENTS_DIR) not in sys.path:
    sys.path.insert(0, str(AGENTS_DIR))

from investigation_evidence import EvidenceItem, gather_evidence  # noqa: E402


@dataclass
class FakeDriver:
    dimension: str
    member: str
    contribution: float
    share_pct: float | None


# A DataIssue-shaped dict whose scope.table IS one of the involved tables.
IN_SCOPE_ISSUE = {
    "id": "issue_in_scope_0001",
    "title": "Khách hàng thiếu mã trong fact_sales_order",
    "severity": "high",
    "scope": {"table": "fact_sales_order", "field": "customer_id"},
    "impacted": {"pct": 12.0},
    "sample_values": ["?", "N/A"],
    "affected_kpis": ["revenue"],
}

# A DataIssue-shaped dict whose scope.table is NOT involved.
OUT_OF_SCOPE_ISSUE = {
    "id": "issue_out_of_scope_0002",
    "title": "Trùng lặp trong dim_unrelated",
    "severity": "medium",
    "scope": {"table": "dim_unrelated", "field": "code"},
    "impacted": {"pct": 3.0},
    "sample_values": ["DUP"],
    "affected_kpis": ["other_kpi"],
}

INVOLVED_TABLES = ("fact_sales_order", "dim_customer")


def _by_class(bundle, klass: str) -> list[EvidenceItem]:
    return [item for item in bundle.items if item.evidence_class == klass]


def test_observed_statements_use_only_driver_numbers() -> None:
    drivers = [
        FakeDriver("customer", "Khách A", 1200.0, 62.5),
        FakeDriver("customer", "Khách B", 700.0, 37.5),
    ]
    bundle = gather_evidence(
        org_id="org1",
        template="commerce_logistics",
        metric_id="revenue",
        drivers=drivers,
        involved_tables=INVOLVED_TABLES,
        period_label="Q1 2024",
        data_health_findings=[],
        rag_search=None,
    )
    observed = _by_class(bundle, "observed")
    assert len(observed) == 2

    text = " ".join(item.statement for item in observed)
    # Numbers present on the drivers DO appear (rounded to 1 dp).
    assert "62.5%" in text
    assert "37.5%" in text
    assert "Khách A" in text
    assert "Khách B" in text
    # No fabricated number: the only other numeric token a driver carries is contribution,
    # which is NOT emitted; nothing computed appears.
    assert "1200" not in text
    assert "700" not in text
    # Observed items carry no SQL/doc fabrication here.
    for item in observed:
        assert item.sql is None
        assert item.document_ref is None


def test_missing_share_pct_renders_question_mark_not_a_computed_number() -> None:
    drivers = [FakeDriver("customer", "Khách C", 999.0, None)]
    bundle = gather_evidence(
        org_id="org1",
        template="commerce_logistics",
        metric_id="revenue",
        drivers=drivers,
        involved_tables=INVOLVED_TABLES,
        period_label="Q1 2024",
        data_health_findings=[],
        rag_search=None,
    )
    observed = _by_class(bundle, "observed")
    assert len(observed) == 1
    assert "?%" in observed[0].statement
    # Did not invent a percentage from contribution.
    assert "999" not in observed[0].statement


def test_in_scope_data_issue_excluded_and_out_of_scope_ignored() -> None:
    drivers = [FakeDriver("customer", "Khách A", 1200.0, 62.5)]
    bundle = gather_evidence(
        org_id="org1",
        template="commerce_logistics",
        metric_id="revenue",
        drivers=drivers,
        involved_tables=INVOLVED_TABLES,
        period_label="Q1 2024",
        data_health_findings=[IN_SCOPE_ISSUE, OUT_OF_SCOPE_ISSUE],
        rag_search=None,
    )

    # In-scope issue is captured as an exclusion; out-of-scope is not.
    excluded_ids = {issue["id"] for issue in bundle.data_health_exclusions}
    assert IN_SCOPE_ISSUE["id"] in excluded_ids
    assert OUT_OF_SCOPE_ISSUE["id"] not in excluded_ids

    # The in-scope issue produces exactly one "unknown" item referencing its title.
    unknown = _by_class(bundle, "unknown")
    assert len(unknown) == 1
    assert IN_SCOPE_ISSUE["title"] in unknown[0].statement
    # The out-of-scope issue's title must NOT appear anywhere.
    all_text = " ".join(item.statement for item in bundle.items)
    assert OUT_OF_SCOPE_ISSUE["title"] not in all_text


def test_inferred_language_is_tentative_and_non_causal() -> None:
    drivers = [
        FakeDriver("customer", "Khách A", 1200.0, 62.5),
        FakeDriver("customer", "Khách B", 700.0, 37.5),
    ]
    bundle = gather_evidence(
        org_id="org1",
        template="commerce_logistics",
        metric_id="revenue",
        drivers=drivers,
        involved_tables=INVOLVED_TABLES,
        period_label="Q1 2024",
        data_health_findings=[],
        rag_search=None,
    )
    inferred = _by_class(bundle, "inferred")
    assert len(inferred) >= 1
    joined = " ".join(item.statement for item in inferred)
    # Tentative, non-causal phrasing present.
    assert "giả thuyết cần kiểm chứng" in joined or "có thể liên quan tới" in joined
    # No bare causal claim.
    assert "nguyên nhân là" not in joined
    assert "gây ra" not in joined


def test_no_documents_records_missing_note() -> None:
    drivers = [FakeDriver("customer", "Khách A", 1200.0, 62.5)]

    def empty_rag(_query: str) -> list[dict]:
        return []

    bundle = gather_evidence(
        org_id="org1",
        template="commerce_logistics",
        metric_id="revenue",
        drivers=drivers,
        involved_tables=INVOLVED_TABLES,
        period_label="Q1 2024",
        data_health_findings=[],
        rag_search=empty_rag,
    )
    assert "không có tài liệu hỗ trợ" in bundle.missing


def test_rag_hit_becomes_inferred_item_with_document_ref() -> None:
    drivers = [FakeDriver("customer", "Khách A", 1200.0, 62.5)]
    captured: dict[str, str] = {}

    def fake_rag(query: str) -> list[dict]:
        captured["query"] = query
        return [
            {"doc_id": "doc-7", "title": "Biên bản họp Q1", "snippet": "ghi chú nội bộ"},
            # Defensive: a hit using alternate key names.
            {"id": "doc-9", "name": "Báo cáo kho", "text": "tồn kho tăng"},
        ]

    bundle = gather_evidence(
        org_id="org1",
        template="commerce_logistics",
        metric_id="revenue",
        drivers=drivers,
        involved_tables=INVOLVED_TABLES,
        period_label="Q1 2024",
        data_health_findings=[],
        rag_search=fake_rag,
    )
    # Query was built from metric + period.
    assert captured["query"] == "revenue Q1 2024"
    # No missing-document note when hits exist.
    assert "không có tài liệu hỗ trợ" not in bundle.missing

    rag_items = [item for item in bundle.items if item.document_ref is not None]
    assert len(rag_items) == 2
    for item in rag_items:
        assert item.evidence_class == "inferred"
        assert item.sql is None
        assert "doc_id" in item.document_ref
        assert "title" in item.document_ref
        assert "snippet" in item.document_ref
    # Alternate key names were normalized.
    refs = {item.document_ref["doc_id"]: item.document_ref for item in rag_items}
    assert refs["doc-9"]["title"] == "Báo cáo kho"
    assert refs["doc-9"]["snippet"] == "tồn kho tăng"


def test_data_health_findings_none_records_unchecked_note_no_fabrication() -> None:
    drivers = [FakeDriver("customer", "Khách A", 1200.0, 62.5)]
    bundle = gather_evidence(
        org_id="org1",
        template="commerce_logistics",
        metric_id="revenue",
        drivers=drivers,
        involved_tables=INVOLVED_TABLES,
        period_label="Q1 2024",
        data_health_findings=None,
        rag_search=None,
    )
    assert "kiểm tra chất lượng dữ liệu chưa chạy" in bundle.missing
    # Nothing fabricated: no exclusions and no "unknown" items when the check did not run.
    assert bundle.data_health_exclusions == ()
    assert _by_class(bundle, "unknown") == []
