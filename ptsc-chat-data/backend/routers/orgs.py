"""Current org lifecycle endpoints: profile, VN tax, members, template apply,
data import, definitions editor, semantic overrides, export, delete, audit prune."""

from __future__ import annotations

import asyncio
import datetime as _dt
import logging
import tempfile
from pathlib import Path
from typing import Any

from fastapi import APIRouter, File, HTTPException, Request, UploadFile

from cache import cache
from config import settings
from data_uploader import import_excel
from definitions_store import get_org_definitions, update_org_definitions
from import_preview import preview_import_source
from mdm import mdm_resolver
from observability import utcnow, utcnow_iso
from org_store import (
    add_org_member,
    get_org,
    list_org_members,
    update_org_dataset_state,
    update_org_profile,
    update_org_vn_tax,
)
from plan_enforcement import seat_limit_status
from privacy_ops import delete_org_bundle, export_org_bundle, prune_audit_log
from routers._deps import _build_access_context, _raise_plan_limit_http
from schemas import (
    DataImportCommitResponse,
    DataImportPreviewResponse,
    DefinitionsAutoSuggestRequest,
    DefinitionsAutoSuggestResponse,
    OrgDataExportResponse,
    OrgDefinitionsResponse,
    OrgDefinitionsUpdateRequest,
    OrgDeleteResponse,
    OrgMemberCreateRequest,
    OrgMemberRecord,
    OrgProfileUpdateRequest,
    OrgSummaryResponse,
    OrgTemplateApplyRequest,
    OrgTemplateApplyResponse,
    OrgUsageResponse,
    SemanticOverrideResponse,
    SemanticOverrideSaveRequest,
    VnTaxUpdateRequest,
)
from template_catalog import apply_template_to_org
from usage_metrics import org_usage_summary
from workspace_dataset import build_dataset_db_path

router = APIRouter()
logger = logging.getLogger(__name__)


@router.get("/api/orgs/current", response_model=OrgSummaryResponse)
async def current_org(request: Request):
    access_context = await _build_access_context(request)
    org = await asyncio.to_thread(get_org, str(access_context.get("org_id") or "default"))
    if not org:
        raise HTTPException(status_code=404, detail="Organization not found")
    return OrgSummaryResponse(**org)


@router.patch("/api/orgs/current", response_model=OrgSummaryResponse)
async def update_current_org(req: OrgProfileUpdateRequest, request: Request):
    access_context = await _build_access_context(request)
    org = await asyncio.to_thread(
        update_org_profile,
        org_id=str(access_context.get("org_id") or "default"),
        org_name=str(req.org_name or "") if req.org_name is not None else None,
        industry=str(req.industry or "") if req.industry is not None else None,
        company_size=str(req.company_size or "") if req.company_size is not None else None,
        country=str(req.country or "") if req.country is not None else None,
        phone=str(req.phone or "") if req.phone is not None else None,
        onboarding_completed=req.onboarding_completed,
    )
    if not org:
        raise HTTPException(status_code=404, detail="Organization not found")
    return OrgSummaryResponse(**org)


@router.patch("/api/orgs/current/vn-tax", response_model=OrgSummaryResponse)
async def update_current_org_vn_tax(req: VnTaxUpdateRequest, request: Request):
    access_context = await _build_access_context(request)
    org = await asyncio.to_thread(
        update_org_vn_tax,
        org_id=str(access_context.get("org_id") or "default"),
        vn_company_legal_name=req.vn_company_legal_name,
        vn_tax_code=req.vn_tax_code,
        vn_tax_address=req.vn_tax_address,
        vn_vat_rate=req.vn_vat_rate,
        vn_invoice_email=req.vn_invoice_email,
    )
    if not org:
        raise HTTPException(status_code=404, detail="Organization not found")
    return OrgSummaryResponse(**org)


@router.get("/api/orgs/current/usage", response_model=OrgUsageResponse)
async def current_org_usage(request: Request):
    access_context = await _build_access_context(request)
    usage = await asyncio.to_thread(org_usage_summary, str(access_context.get("org_id") or "default"))
    return OrgUsageResponse(**usage)


@router.get("/api/orgs/current/members", response_model=list[OrgMemberRecord])
async def current_org_members(request: Request):
    access_context = await _build_access_context(request)
    members = await asyncio.to_thread(list_org_members, str(access_context.get("org_id") or "default"))
    return [OrgMemberRecord(**member) for member in members]


@router.post("/api/orgs/current/members", response_model=OrgMemberRecord)
async def create_current_org_member(req: OrgMemberCreateRequest, request: Request):
    access_context = await _build_access_context(request)
    org_id = str(access_context.get("org_id") or "default")
    seat_payload = seat_limit_status(org_id, prospective_user_id=req.user_id)
    if not seat_payload.get("allowed"):
        _raise_plan_limit_http(seat_payload)
    member = await asyncio.to_thread(
        add_org_member,
        org_id=org_id,
        user_id=req.user_id,
        user_email=str(req.user_email or ""),
        role=req.role,
        invited_by=str(access_context.get("user_id") or ""),
    )
    return OrgMemberRecord(**member)


@router.post("/api/orgs/current/template", response_model=OrgTemplateApplyResponse)
async def apply_current_org_template(req: OrgTemplateApplyRequest, request: Request):
    access_context = await _build_access_context(request)
    try:
        payload = await asyncio.to_thread(
            apply_template_to_org,
            org_id=str(access_context.get("org_id") or "default"),
            template_slug=req.template_slug,
            bootstrap_sample_corpus=bool(req.bootstrap_sample_corpus),
            mode=str(req.mode or "keep"),
        )
    except ValueError as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc
    return OrgTemplateApplyResponse(**payload)


@router.post("/api/orgs/current/data/import-preview", response_model=DataImportPreviewResponse)
async def current_org_data_import_preview(
    request: Request,
    file: UploadFile = File(...),
):
    access_context = await _build_access_context(request)
    org = await asyncio.to_thread(get_org, str(access_context.get("org_id") or "default"))
    if not org:
        raise HTTPException(status_code=404, detail="Organization not found")

    raw = await file.read()
    filename = str(file.filename or "upload.xlsx").strip() or "upload.xlsx"

    with tempfile.TemporaryDirectory(prefix="orca-import-preview-") as temp_dir:
        temp_path = Path(temp_dir) / filename
        temp_path.write_bytes(raw)
        try:
            payload = await asyncio.to_thread(
                preview_import_source,
                source_path=temp_path,
                template=str(org.get("industry") or "heavy_industry"),
                file_name=filename,
                file_size_bytes=len(raw),
                plan=str(org.get("plan") or "trial"),
            )
        except ValueError as exc:
            raise HTTPException(status_code=400, detail=str(exc)) from exc
    return DataImportPreviewResponse(**payload)


@router.post("/api/orgs/current/data/import", response_model=DataImportCommitResponse)
async def current_org_data_import(
    request: Request,
    file: UploadFile = File(...),
):
    access_context = await _build_access_context(request)
    org_id = str(access_context.get("org_id") or "default")
    org = await asyncio.to_thread(get_org, org_id)
    if not org:
        raise HTTPException(status_code=404, detail="Organization not found")
    if str(settings.DATA_CONNECTOR or "").strip().lower() != "sqlite":
        raise HTTPException(status_code=501, detail="Full import commit is currently implemented for SQLite workspaces only.")

    raw = await file.read()
    filename = str(file.filename or "upload.xlsx").strip() or "upload.xlsx"
    template_slug = str(org.get("industry") or "heavy_industry")

    with tempfile.TemporaryDirectory(prefix="orca-import-commit-") as temp_dir:
        temp_path = Path(temp_dir) / filename
        temp_path.write_bytes(raw)
        try:
            preview = await asyncio.to_thread(
                preview_import_source,
                source_path=temp_path,
                template=template_slug,
                file_name=filename,
                file_size_bytes=len(raw),
                plan=str(org.get("plan") or "trial"),
            )
            dataset_db_path = build_dataset_db_path(org_id, template_slug, utcnow().strftime("%Y%m%d%H%M%S"))
            result = await asyncio.to_thread(
                import_excel,
                temp_path,
                dataset_db_path,
                template=template_slug,
                replace=True,
                backup=False,
            )
        except ValueError as exc:
            raise HTTPException(status_code=400, detail=str(exc)) from exc

    updated_org = await asyncio.to_thread(
        update_org_dataset_state,
        org_id=org_id,
        active_import_batch_id=result.batch_id,
        active_sqlite_db_path=result.db_path,
        active_import_source_path=result.source_path,
        active_imported_at=utcnow_iso(),
    )
    await mdm_resolver.load_from_db(result.db_path)
    return DataImportCommitResponse(
        org=OrgSummaryResponse(**(updated_org or org)),
        batch_id=result.batch_id,
        file_name=filename,
        file_size_bytes=len(raw),
        template_slug=template_slug,
        imported_tables=result.tables,
        warnings=result.warnings,
        activated=True,
        notes=[
            "Imported data was written into an org-isolated SQLite mart.",
            "Subsequent SQLite queries for this workspace now resolve against the imported mart automatically.",
            *preview.get("notes", []),
        ],
    )


@router.get("/api/orgs/current/definitions", response_model=OrgDefinitionsResponse)
async def current_org_definitions(request: Request):
    access_context = await _build_access_context(request)
    org_id = str(access_context.get("org_id") or "default")
    org = await asyncio.to_thread(get_org, org_id)
    if not org:
        raise HTTPException(status_code=404, detail="Organization not found")
    payload = await asyncio.to_thread(
        get_org_definitions,
        org_id,
        str(org.get("industry") or "heavy_industry"),
    )
    return OrgDefinitionsResponse(**payload)


@router.patch("/api/orgs/current/definitions", response_model=OrgDefinitionsResponse)
async def update_current_org_definitions(req: OrgDefinitionsUpdateRequest, request: Request):
    access_context = await _build_access_context(request)
    org_id = str(access_context.get("org_id") or "default")
    org = await asyncio.to_thread(get_org, org_id)
    if not org:
        raise HTTPException(status_code=404, detail="Organization not found")
    payload = await asyncio.to_thread(
        update_org_definitions,
        org_id=org_id,
        template_slug=str(org.get("industry") or "heavy_industry"),
        metric_updates=[item.model_dump(exclude_none=False) for item in req.metrics],
        column_updates=[item.model_dump(exclude_none=False) for item in req.columns],
    )
    return OrgDefinitionsResponse(**payload)


@router.post("/api/orgs/current/definitions/auto-suggest", response_model=DefinitionsAutoSuggestResponse)
async def definitions_auto_suggest(req: DefinitionsAutoSuggestRequest, request: Request):
    """LLM-based column description generator (F4.3).

    Uses gpt-4o-mini to suggest a business-friendly description for a given
    table.column, optionally seeded with up to 5 sample values.
    Rate limit: 50 calls/org/day enforced via usage_metrics.
    Degrades to an empty suggestion when OPENAI_API_KEY is absent.
    """
    access_context = await _build_access_context(request)
    org_id = str(access_context.get("org_id") or "default")

    table = str(req.table_name or "").strip()
    column = str(req.column_name or "").strip()
    if not table or not column:
        raise HTTPException(status_code=400, detail="table_name and column_name are required")

    _DAILY_AUTO_SUGGEST_LIMIT = 50
    _rate_key = f"auto_suggest_daily:{org_id}"
    today_count = int(cache.get(_rate_key) or 0)
    if today_count >= _DAILY_AUTO_SUGGEST_LIMIT:
        return DefinitionsAutoSuggestResponse(
            table_name=table,
            column_name=column,
            suggested_description="",
            rate_limited=True,
        )

    api_key = str(getattr(settings, "OPENAI_API_KEY", "") or "").strip()
    if not api_key.startswith("sk-"):
        return DefinitionsAutoSuggestResponse(
            table_name=table, column_name=column, suggested_description=""
        )

    samples_str = ""
    if req.sample_values:
        samples_str = "\nSample values: " + ", ".join(str(v) for v in req.sample_values[:5])

    prompt = (
        f"You are a data analyst writing documentation for a Vietnamese enterprise analytics platform.\n"
        f"Write a concise business description (1–2 sentences, in Vietnamese) for the following database column:\n\n"
        f"Table: {table}\nColumn: {column}{samples_str}\n\n"
        f"Description:"
    )

    def _call_llm() -> str:
        try:
            from openai import OpenAI
            client = OpenAI(api_key=api_key)
            resp = client.chat.completions.create(
                model=settings.SAVING_MODEL,
                messages=[{"role": "user", "content": prompt}],
                extra_body={"max_completion_tokens": 150},
                temperature=0.3,
            )
            return (resp.choices[0].message.content or "").strip()
        except Exception:
            return ""

    suggestion = await asyncio.to_thread(_call_llm)

    now = _dt.datetime.utcnow()
    seconds_left = int((_dt.datetime(now.year, now.month, now.day) + _dt.timedelta(days=1) - now).total_seconds())
    cache.set(_rate_key, today_count + 1, expire=max(seconds_left, 60))

    return DefinitionsAutoSuggestResponse(
        table_name=table,
        column_name=column,
        suggested_description=suggestion,
    )


@router.get("/api/orgs/current/semantic", response_model=SemanticOverrideResponse)
async def get_current_org_semantic(request: Request):
    """C4.1 — Return latest semantic override YAML + version history."""
    access_context = await _build_access_context(request)
    org_id = str(access_context.get("org_id") or "default")
    from semantic_overrides import load_latest_override, list_override_versions
    import yaml as _yaml
    payload = await asyncio.to_thread(load_latest_override, org_id)
    history = await asyncio.to_thread(list_override_versions, org_id)
    try:
        override_yaml = _yaml.safe_dump(payload, sort_keys=False, allow_unicode=True) if payload else ""
    except Exception:
        override_yaml = ""
    latest_version = history[0]["version"] if history else None
    return SemanticOverrideResponse(
        org_id=org_id,
        override_yaml=override_yaml,
        version=latest_version,
        history=history,
    )


@router.put("/api/orgs/current/semantic", response_model=SemanticOverrideResponse)
async def put_current_org_semantic(req: SemanticOverrideSaveRequest, request: Request):
    """C4.1 — Save a new semantic override version; atomic, prunes history to 10."""
    access_context = await _build_access_context(request)
    org_id = str(access_context.get("org_id") or "default")
    user_id = str(access_context.get("user_id") or "")
    from semantic_overrides import save_semantic_override, load_latest_override, list_override_versions
    import yaml as _yaml
    try:
        parsed = _yaml.safe_load(req.override_yaml or "")
    except Exception as exc:
        raise HTTPException(status_code=400, detail=f"Invalid YAML: {exc}") from exc
    if parsed is not None and not isinstance(parsed, dict):
        raise HTTPException(status_code=400, detail="Override YAML must be a mapping (dict) at root level")
    await asyncio.to_thread(
        save_semantic_override,
        org_id,
        req.template or "heavy_industry",
        req.override_yaml or "",
        updated_by=req.updated_by or user_id,
    )
    payload = await asyncio.to_thread(load_latest_override, org_id)
    history = await asyncio.to_thread(list_override_versions, org_id)
    try:
        override_yaml = _yaml.safe_dump(payload, sort_keys=False, allow_unicode=True) if payload else ""
    except Exception:
        override_yaml = req.override_yaml or ""
    latest_version = history[0]["version"] if history else None
    return SemanticOverrideResponse(
        org_id=org_id,
        override_yaml=override_yaml,
        version=latest_version,
        history=history,
    )


@router.get("/api/orgs/current/export", response_model=OrgDataExportResponse)
async def current_org_export(request: Request, mask_pii: bool = False):
    access_context = await _build_access_context(request)
    if str(access_context.get("role") or "").strip().lower() not in {"admin", "owner"}:
        raise HTTPException(status_code=403, detail="Only admins can export org data")
    export = await asyncio.to_thread(
        export_org_bundle,
        org_id=str(access_context.get("org_id") or "default"),
        mask_pii=bool(mask_pii),
    )
    return OrgDataExportResponse(**export)


@router.delete("/api/orgs/current", response_model=OrgDeleteResponse)
async def current_org_delete(request: Request):
    access_context = await _build_access_context(request)
    if str(access_context.get("role") or "").strip().lower() not in {"admin", "owner"}:
        raise HTTPException(status_code=403, detail="Only admins can delete org data")
    deleted = await asyncio.to_thread(
        delete_org_bundle,
        org_id=str(access_context.get("org_id") or "default"),
    )
    return OrgDeleteResponse(**deleted)


@router.post("/api/orgs/current/audit/prune")
async def current_org_audit_prune(request: Request, dry_run: bool = False):
    """C7.6 — Prune audit_log rows older than the org's retention window (floor: 90 days)."""
    access_context = await _build_access_context(request)
    if str((access_context or {}).get("role") or "").strip().lower() not in {"admin", "owner"}:
        raise HTTPException(status_code=403, detail="Admin role required to prune audit log.")
    result = await asyncio.to_thread(
        prune_audit_log,
        org_id=str((access_context or {}).get("org_id") or "default"),
        dry_run=bool(dry_run),
    )
    return result
