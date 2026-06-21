"""Investigation evidence — gather and CLASSIFY evidence for an investigation's drivers.

Reuses existing data-health (DataIssue) findings and RAG retrieval, with strictly
NON-causal language. This module is pure assembly + classification:

- It NEVER invents numbers — every figure comes from the driver objects passed in.
- It NEVER calls an LLM and NEVER executes SQL or opens a DB connection itself.
- Correlation is NEVER stated as cause; inferred items use explicitly tentative
  phrasing ("có thể liên quan tới…", "giả thuyết cần kiểm chứng").

Three evidence classes:
- "observed"  — directly measured (from a driver object); carries SQL lineage if known.
- "inferred"  — plausible-but-unproven; tentative, non-causal phrasing only.
- "unknown"   — flagged for exclusion because a data-health issue touches the data.

Companion to agents/investigation.py (see `_fetch_rag_evidence` for the RAG pattern)
and data_issue.py (DataIssue shape: id/title/severity/scope{table,field,...}/...).
"""

from __future__ import annotations

from dataclasses import dataclass
from typing import Any, Callable, Literal

EvidenceClass = Literal["observed", "inferred", "unknown"]


@dataclass(frozen=True)
class EvidenceItem:
    evidence_class: EvidenceClass
    statement: str  # Vietnamese, NON-causal
    sql: str | None  # SQL lineage if directly observed, else None
    document_ref: dict[str, Any] | None  # {"doc_id","title","snippet"} if from RAG, else None


@dataclass(frozen=True)
class EvidenceBundle:
    items: tuple[EvidenceItem, ...]
    data_health_exclusions: tuple[dict[str, Any], ...]  # DataIssue-shaped dicts touching involved tables
    missing: tuple[str, ...]  # named absent evidence


def _share_pct_text(share_pct: Any) -> str:
    """Render a driver's share_pct WITHOUT inventing a value.

    Numbers come ONLY from the driver objects. If absent, emit '?' — never a computed figure.
    """
    if share_pct is None:
        return "?"
    try:
        return str(round(float(share_pct), 1))
    except (TypeError, ValueError):
        return "?"


def _doc_field(hit: dict[str, Any], *keys: str) -> Any:
    """Defensively read the first present key from a RAG hit dict (key names vary)."""
    for key in keys:
        if key in hit and hit[key] not in (None, ""):
            return hit[key]
    return None


def gather_evidence(
    *,
    org_id: str,
    template: str,
    metric_id: str,
    drivers: list[Any],  # objects with .dimension, .member, .contribution, .share_pct (duck-typed)
    involved_tables: tuple[str, ...],
    period_label: str,
    data_health_findings: list[dict[str, Any]] | None = None,  # optional pre-fetched DataIssue dicts (Brief C)
    rag_search: Callable[[str], list[dict[str, Any]]] | None = None,  # optional injected RAG retriever
) -> EvidenceBundle:
    """Assemble a classified, non-causal evidence bundle for an investigation's drivers.

    See module docstring for the guarantees (no invented numbers, no LLM, no SQL execution,
    no causal claims). `org_id`/`template` are carried for symmetry with the rest of the
    agent surface; they are not used to fetch anything here (this layer is pure assembly).
    """
    items: list[EvidenceItem] = []
    exclusions: list[dict[str, Any]] = []
    missing: list[str] = []

    # 1. OBSERVED — one item per driver. Numbers come ONLY from the driver object.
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
                sql=None,
                document_ref=None,
            )
        )

    # 2. INFERRED — tentative, NON-causal hypothesis about the spread of contribution.
    #    Only when there are ≥2 drivers; kept generic and explicitly unproven.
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

    # 3. UNKNOWN / data-health exclusion. From pre-fetched DataIssue dicts (Brief C).
    if data_health_findings is None:
        # Do NOT fabricate — record the absence of a data-quality check.
        missing.append("kiểm tra chất lượng dữ liệu chưa chạy")
    else:
        involved = set(involved_tables)
        for finding in data_health_findings:
            scope = finding.get("scope") or {}
            table = scope.get("table")
            if table in involved:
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

    # 4. RAG — inferred items from retrieved documents (no causal claim). Defensive about keys.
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
                        f"Tài liệu \"{label}\" có thể liên quan tới biến động {metric_id} "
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
