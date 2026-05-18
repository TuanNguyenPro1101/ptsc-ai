"""MCP tool handler: orca.semantic.lookup — KPI metric definition lookup."""
from __future__ import annotations

from typing import Any


async def handle(input_data: dict[str, Any], *, org_id: str, db_path: str) -> dict[str, Any]:
    """Return metric definitions matching the given name/template from the registry."""
    from metric_registry import load_effective_metric_records

    metric_name = str(input_data.get("metric_name") or "").strip().lower()
    template_slug = str(input_data.get("template_slug") or "").strip() or None

    records = load_effective_metric_records(org_id=org_id, template_name=template_slug)

    if metric_name:
        records = [
            r for r in records
            if metric_name in str(r.get("name") or "").lower()
            or metric_name in str(r.get("label") or "").lower()
            or any(metric_name in str(a).lower() for a in (r.get("aliases") or []))
        ]

    # Return only safe fields (no formula internals for external agents)
    return {
        "metrics": [
            {
                "name": r.get("name"),
                "label": r.get("label"),
                "description": r.get("description"),
                "grain": r.get("grain"),
                "tags": r.get("tags") or [],
                "aliases": r.get("aliases") or [],
                "approval_status": r.get("approval_status"),
                "approved_by": r.get("approved_by"),
            }
            for r in records
        ],
        "count": len(records),
    }
