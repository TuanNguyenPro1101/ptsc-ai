"""Evidence classification helpers for investigation artifacts.

Pure assembly layer: turns measured drivers + optional data-health/RAG inputs
into observed / inferred / unknown evidence items without inventing numbers.
"""

from __future__ import annotations

from dataclasses import dataclass
from typing import Any, Callable, Literal

EvidenceClass = Literal["observed", "inferred", "unknown"]


@dataclass(frozen=True)
class EvidenceItem:
    evidence_class: EvidenceClass
    statement: str
    sql: str | None
    document_ref: dict[str, Any] | None


@dataclass(frozen=True)
class EvidenceBundle:
    items: tuple[EvidenceItem, ...]
    data_health_exclusions: tuple[dict[str, Any], ...]
    missing: tuple[str, ...]


def _share_pct_text(share_pct: Any) -> str:
    if share_pct is None:
        return "?"
    try:
        return str(round(float(share_pct), 1))
    except (TypeError, ValueError):
        return "?"


def _doc_field(hit: dict[str, Any], *keys: str) -> Any:
    for key in keys:
        if key in hit and hit[key] not in (None, ""):
            return hit[key]
    return None


def gather_evidence(
    *,
    org_id: str,
    template: str,
    metric_id: str,
    drivers: list[Any],
    involved_tables: tuple[str, ...],
    period_label: str,
    data_health_findings: list[dict[str, Any]] | None = None,
    rag_search: Callable[[str], list[dict[str, Any]]] | None = None,
) -> EvidenceBundle:
    del org_id, template

    items: list[EvidenceItem] = []
    exclusions: list[dict[str, Any]] = []
    missing: list[str] = []

    for driver in drivers:
        member = getattr(driver, "member", None)
        share_pct = getattr(driver, "share_pct", None)
        statement = (
            f"{member} đóng góp {_share_pct_text(share_pct)}% "
            f"vào thay đổi {metric_id} trong kỳ {period_label}."
        )
        items.append(
            EvidenceItem(
                evidence_class="observed",
                statement=statement,
                sql=getattr(driver, "evidence_sql", None),
                document_ref=None,
            )
        )

    if len(drivers) >= 2:
        items.append(
            EvidenceItem(
                evidence_class="inferred",
                statement=(
                    f"Mức đóng góp phân bố không đều giữa các yếu tố có thể liên quan tới "
                    f"biến động {metric_id} trong kỳ {period_label}; đây là giả thuyết cần "
                    f"kiểm chứng, chưa phải kết luận nhân quả."
                ),
                sql=None,
                document_ref=None,
            )
        )

    if data_health_findings is None:
        missing.append("kiểm tra chất lượng dữ liệu chưa chạy")
    else:
        involved = set(involved_tables)
        for finding in data_health_findings:
            scope = finding.get("scope") or {}
            if scope.get("table") not in involved:
                continue
            exclusions.append(finding)
            title = finding.get("title") or finding.get("id") or "vấn đề dữ liệu"
            items.append(
                EvidenceItem(
                    evidence_class="unknown",
                    statement=(
                        f"Thay đổi có thể bị ảnh hưởng bởi vấn đề dữ liệu: {title} — "
                        f"cần loại trừ trước khi kết luận."
                    ),
                    sql=None,
                    document_ref=None,
                )
            )

    rag_hits: list[dict[str, Any]] = []
    if rag_search is not None:
        try:
            rag_hits = rag_search(f"{metric_id} {period_label}") or []
        except Exception:
            rag_hits = []

    if not rag_hits:
        missing.append("không có tài liệu hỗ trợ")
    else:
        for hit in rag_hits:
            doc_id = _doc_field(hit, "doc_id", "id", "document_id", "source_ref")
            title = _doc_field(hit, "title", "name", "citation")
            snippet = _doc_field(hit, "snippet", "text", "content", "excerpt")
            label = title or doc_id or "tài liệu nội bộ"
            items.append(
                EvidenceItem(
                    evidence_class="inferred",
                    statement=(
                        f'Tài liệu "{label}" có thể liên quan tới biến động {metric_id} '
                        f"trong kỳ {period_label}; cần đối chiếu, chưa phải bằng chứng nhân quả."
                    ),
                    sql=None,
                    document_ref={
                        "doc_id": doc_id,
                        "title": title,
                        "snippet": snippet,
                    },
                )
            )

    return EvidenceBundle(
        items=tuple(items),
        data_health_exclusions=tuple(exclusions),
        missing=tuple(missing),
    )
