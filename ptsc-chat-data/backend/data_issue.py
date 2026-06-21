from __future__ import annotations

from dataclasses import dataclass
from hashlib import sha1
from typing import Any

from pii import mask as mask_pii


def severity_for(impacted_pct: float, scope_kind: str) -> str:
    """Map deterministic coverage + scope to a user-facing severity bucket."""

    pct = max(float(impacted_pct or 0.0), 0.0)
    scope = str(scope_kind or "").strip().lower()

    if scope in {"workspace", "tenant", "readiness"}:
        pct = max(pct, 100.0)
    elif scope in {"dimension", "lookup", "master"}:
        pct *= 1.25
    elif scope in {"field", "column"}:
        pct *= 0.9

    if pct >= 20.0:
        return "critical"
    if pct >= 10.0:
        return "high"
    if pct >= 1.0:
        return "medium"
    return "low"


def stable_issue_id(*parts: Any) -> str:
    raw = "|".join(str(part or "").strip() for part in parts)
    return f"issue_{sha1(raw.encode('utf-8')).hexdigest()[:16]}"


def mask_sample_values(values: list[str] | tuple[str, ...] | None) -> tuple[str, ...]:
    masked: list[str] = []
    for value in values or ():
        text = str(value or "").strip()
        if not text:
            continue
        masked.append(mask_pii(text))
    return tuple(masked)


@dataclass(frozen=True)
class DataIssue:
    id: str
    title: str
    severity: str
    scope: dict[str, Any]
    impacted: dict[str, Any]
    sample_values: tuple[str, ...]
    affected_kpis: tuple[str, ...]
    business_impact: str | None
    likely_cause: str
    remediation_steps: tuple[str, ...]
    actions: tuple[dict[str, Any], ...]
    owner: str | None
    status: str
    source_batch_id: str | None
    created_at: str
    resolved_at: str | None
    evidence: tuple[dict[str, Any], ...]

    def to_dict(self) -> dict[str, Any]:
        return {
            "id": self.id,
            "title": self.title,
            "severity": self.severity,
            "scope": dict(self.scope or {}),
            "impacted": dict(self.impacted or {}),
            "sample_values": list(self.sample_values or ()),
            "affected_kpis": list(self.affected_kpis or ()),
            "business_impact": self.business_impact,
            "likely_cause": self.likely_cause,
            "remediation_steps": list(self.remediation_steps or ()),
            "actions": [dict(action or {}) for action in (self.actions or ())],
            "owner": self.owner,
            "status": self.status,
            "source_batch_id": self.source_batch_id,
            "created_at": self.created_at,
            "resolved_at": self.resolved_at,
            "evidence": [dict(item or {}) for item in (self.evidence or ())],
        }
