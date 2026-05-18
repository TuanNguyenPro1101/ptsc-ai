from __future__ import annotations

import importlib.util
import sys
from pathlib import Path
from typing import Any

from metric_registry import get_current_org_template, load_effective_metric_records
from org_store import get_org
from tenant_overrides import load_override_payload, override_file_path, save_override_payload

_TEMPLATES_DIR = Path(__file__).resolve().parents[1] / "templates"


def _humanize(value: str) -> str:
    return str(value or "").strip().replace("_", " ").title()


def _template_slug_for_org(org_id: str, template_slug: str | None = None) -> str:
    if template_slug:
        return str(template_slug).strip()
    org = get_org(org_id)
    industry = str((org or {}).get("industry") or "").strip()
    return industry or get_current_org_template()


def _load_contract(template_slug: str):
    contract_path = _TEMPLATES_DIR / template_slug / "data_contract.py"
    if not contract_path.exists():
        return ()

    spec = importlib.util.spec_from_file_location(f"definitions_{template_slug}_contract", contract_path)
    if spec is None or spec.loader is None:
        return ()
    module = importlib.util.module_from_spec(spec)
    sys.modules[f"definitions_{template_slug}_contract"] = module
    spec.loader.exec_module(module)

    for attr in ("IMPORT_CONTRACT", "HEAVY_INDUSTRY_IMPORT_CONTRACT", "FNA_EXCEL_IMPORT_CONTRACT"):
        if hasattr(module, attr):
            return getattr(module, attr)
    return ()


def _template_column_records(template_slug: str, org_id: str) -> list[dict[str, Any]]:
    payload = load_override_payload(org_id)
    overrides = payload.get("columns") or {}
    records: list[dict[str, Any]] = []
    for table in _load_contract(template_slug):
        table_name = str(getattr(table, "table_name", getattr(table, "name", "")) or "").strip()
        description = str(getattr(table, "description", "") or "").strip()
        for column in getattr(table, "columns", []) or []:
            column_name = str(getattr(column, "name", "") or "").strip()
            key = f"{table_name}.{column_name}"
            override = overrides.get(key) or {}
            records.append(
                {
                    "table_name": table_name,
                    "table_label": _humanize(table_name),
                    "table_description": description,
                    "column_name": column_name,
                    "label": str(override.get("label") or _humanize(column_name)).strip(),
                    "description": str(override.get("description") or getattr(column, "description", "") or "").strip(),
                    "dtype": str(getattr(column, "dtype", "") or "").strip(),
                    "required": bool(getattr(column, "required", True)),
                    "overridden": bool(override),
                }
            )
    return records


def get_org_definitions(org_id: str, template_slug: str | None = None) -> dict[str, Any]:
    resolved_template = _template_slug_for_org(org_id, template_slug)
    payload = load_override_payload(org_id)
    metrics = load_effective_metric_records(org_id=org_id, template_name=resolved_template)
    columns = _template_column_records(resolved_template, org_id)
    metric_override_count = sum(1 for item in metrics if item.get("overridden"))
    column_override_count = sum(1 for item in columns if item.get("overridden"))
    path = override_file_path(org_id)
    return {
        "org_id": org_id,
        "template_slug": resolved_template,
        "metrics": metrics,
        "columns": columns,
        "metric_override_count": metric_override_count,
        "column_override_count": column_override_count,
        "updated_at": str(payload.get("updated_at") or "") or None,
        "override_file": str(path) if path.exists() else None,
        "notes": [
            "Template defaults are loaded from templates/<industry>/metrics.yml and data_contract.py.",
            "Only edited fields are written to tenant_overrides/<org_id>.yml.",
        ],
    }


def update_org_definitions(
    *,
    org_id: str,
    template_slug: str | None = None,
    metric_updates: list[dict[str, Any]] | None = None,
    column_updates: list[dict[str, Any]] | None = None,
) -> dict[str, Any]:
    resolved_template = _template_slug_for_org(org_id, template_slug)
    payload = load_override_payload(org_id)
    payload["template_slug"] = resolved_template
    metric_overrides = dict(payload.get("metrics") or {})
    column_overrides = dict(payload.get("columns") or {})

    for raw in metric_updates or []:
        name = str(raw.get("name") or "").strip()
        if not name:
            continue
        if bool(raw.get("clear_override")):
            metric_overrides.pop(name, None)
            continue
        entry = dict(metric_overrides.get(name) or {})
        for field in ("label", "description", "formula_expression", "grain", "owner", "approved_by", "approved_at"):
            if raw.get(field) is not None:
                entry[field] = raw.get(field)
        for field in ("tags", "aliases"):
            if raw.get(field) is not None:
                entry[field] = [str(item).strip() for item in (raw.get(field) or []) if str(item).strip()]
        metric_overrides[name] = entry

    for raw in column_updates or []:
        table_name = str(raw.get("table_name") or "").strip()
        column_name = str(raw.get("column_name") or "").strip()
        if not table_name or not column_name:
            continue
        key = f"{table_name}.{column_name}"
        if bool(raw.get("clear_override")):
            column_overrides.pop(key, None)
            continue
        entry = dict(column_overrides.get(key) or {})
        for field in ("label", "description"):
            if raw.get(field) is not None:
                entry[field] = raw.get(field)
        column_overrides[key] = entry

    payload["metrics"] = metric_overrides
    payload["columns"] = column_overrides
    save_override_payload(org_id, payload)
    return get_org_definitions(org_id, resolved_template)
