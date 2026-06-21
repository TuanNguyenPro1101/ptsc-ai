"""Current org lifecycle endpoints: profile, VN tax, members, template apply,
data import, definitions editor, semantic overrides, export, delete, audit prune."""

from __future__ import annotations

import asyncio
import datetime as _dt
import hashlib
import json
import logging
import tempfile
import secrets
from pathlib import Path
from typing import Any

import httpx
from fastapi import APIRouter, Depends, File, Form, HTTPException, Request, UploadFile
from starlette.datastructures import UploadFile as StarletteUploadFile

from artifact_store import create_artifact, get_artifact, list_artifacts
from cache import bump_org_cache_version, cache
from config import settings
from dashboard import build_dashboard
from definitions_store import get_org_definitions, update_org_definitions
from feature_settings_store import (
    FEATURE_KEY_AI_EXCEL_IMPORT,
    FEATURE_KEY_WEB_SEARCH,
    resolve_ai_excel_import_feature_state,
    resolve_web_search_feature_state,
    upsert_feature_setting,
)
from llm import generate_text_sync
from mdm import mdm_resolver
from observability import utcnow, utcnow_iso
from org_store import (
    add_org_member,
    get_org,
    get_org_setup_state,
    invite_expires_at,
    invite_org_member,
    list_org_members,
    reset_org_dataset_state,
    update_org_setup_state,
    update_org_dataset_state,
    update_org_profile,
    update_org_vn_tax,
)
from plan_enforcement import seat_limit_status
from privacy_ops import delete_org_bundle, export_org_bundle, prune_audit_log
from request_context import RequestContext, request_context_scope
from readiness import build_org_readiness, build_readiness_data_issues
from routers._deps import (
    _build_access_context,
    _ops_store,
    _raise_plan_limit_http,
    _require_admin_role,
    _require_authenticated_access,
)
from activation import TIER_FEATURES, lookup_key, redeem_key, validate_key
from schemas import (
    DataImportCommitResponse,
    DataImportPreviewResponse,
    DataIssueRecheckRequest,
    DataImportRollbackRequest,
    DataImportRollbackResponse,
    DefinitionsAutoSuggestRequest,
    DefinitionsAutoSuggestResponse,
    OrgActivationRequest,
    OrgActivationResponse,
    OrgDataExportResponse,
    OrgDashboardResponse,
    OrgInvestigationRequest,
    OrgDefinitionsResponse,
    OrgDefinitionsUpdateRequest,
    OrgDeleteResponse,
    OrgDocumentFromUrlRequest,
    OrgDocumentRecord,
    OrgDocumentUploadResponse,
    OrgDataIssuesResponse,
    OrgFeatureSettingState,
    OrgFeatureSettingUpdateRequest,
    OrgFeatureSettingsResponse,
    OrgMemberInviteResponse,
    OrgReadinessResponse,
    OrgMemberCreateRequest,
    OrgMemberInviteRequest,
    OrgMemberRecord,
    OrgProfileUpdateRequest,
    OrgSetupStateResponse,
    OrgSetupStateUpdateRequest,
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
from agents.excel_schema_import import build_preview_payload, commit_with_mapping
from replace_period_import import RollbackBlockedError, rollback_replace_period_batch

router = APIRouter()
logger = logging.getLogger(__name__)


def _is_import_schema_mismatch_error(exc: Exception) -> bool:
    text = f"{type(exc).__name__}: {exc}".lower()
    return any(
        marker in text
        for marker in (
            "undefinedcolumn",
            "undefinedtable",
            "does not exist",
            "no column named",
            "has no column",
        )
    ) and any(marker in text for marker in ("column", "table", "relation", "schema"))


def _capture_import_warning(
    *,
    org_id: str,
    template_slug: str,
    status_code: int,
    code: str,
    detail: Any,
) -> None:
    try:
        import sentry_sdk
    except Exception:
        return

    try:
        sentry_sdk.capture_event(
            {
                "level": "warning",
                "message": f"workspace_import_failure:{code}",
                "tags": {
                    "surface": "workspace_import",
                    "org_id": org_id,
                    "template": template_slug,
                    "status_code": str(status_code),
                    "error_code": code,
                },
                "extra": {
                    "detail": detail,
                },
            }
        )
    except Exception:
        logger.debug("workspace import warning capture failed", exc_info=True)


def _build_org_feature_settings_payload(*, org_id: str, org: dict[str, Any] | None = None) -> OrgFeatureSettingsResponse:
    web_search = resolve_web_search_feature_state(org_id=org_id, org=org)
    ai_excel_import = resolve_ai_excel_import_feature_state(org_id=org_id, org=org)
    return OrgFeatureSettingsResponse(
        org_id=org_id,
        web_search=OrgFeatureSettingState(**web_search),
        ai_excel_import=OrgFeatureSettingState(**ai_excel_import),
    )


def _resolve_ai_excel_import_runtime_state(
    *,
    org_id: str,
    org: dict[str, Any] | None,
    file_count: int,
) -> tuple[dict[str, Any], bool, str | None]:
    state = resolve_ai_excel_import_feature_state(org_id=org_id, org=org)
    available = bool(state.get("allowed") and state.get("enabled"))
    locked_reason: str | None = None
    if not state.get("allowed"):
        locked_reason = str(state.get("locked_reason") or "").strip() or None
    elif not state.get("enabled"):
        locked_reason = "Workspace admin đang tắt AI Excel Import."

    max_files = max(int(settings.AI_EXCEL_IMPORT_MAX_FILES or 10), 1)
    if available and file_count > max_files:
        available = False
        locked_reason = f"AI mapping hiện hỗ trợ tối đa {max_files} file cho mỗi lần import."

    return state, available, locked_reason


def _coerce_upload_list(
    *,
    file: UploadFile | None,
    files: list[UploadFile] | None,
) -> list[UploadFile]:
    uploads: list[UploadFile] = []
    if file is not None:
        uploads.append(file)
    if files:
        uploads.extend(item for item in files if item is not None)
    deduped: list[UploadFile] = []
    seen: set[int] = set()
    for item in uploads:
        marker = id(item)
        if marker in seen:
            continue
        seen.add(marker)
        deduped.append(item)
    return deduped


async def _multipart_uploads(request: Request) -> list[UploadFile]:
    """Collect file uploads from all client shapes: file, repeated files, files[]."""
    form = await request.form()
    uploads: list[UploadFile] = []
    seen: set[int] = set()
    for field_name in ("file", "files", "files[]"):
        for item in form.getlist(field_name):
            if not isinstance(item, StarletteUploadFile):
                continue
            marker = id(item)
            if marker in seen:
                continue
            seen.add(marker)
            uploads.append(item)  # type: ignore[arg-type]
    return uploads


def _parse_optional_mapping_plan(mapping_plan_json: str | None) -> dict[str, Any] | None:
    raw = str(mapping_plan_json or "").strip()
    if not raw:
        return None
    parsed = json.loads(raw)
    if not isinstance(parsed, dict):
        raise ValueError("mapping_plan_json must be a JSON object")
    return parsed


async def _materialize_upload_entries(uploads: list[UploadFile], *, temp_dir: str) -> tuple[list[dict[str, Any]], str, int]:
    if not uploads:
        raise ValueError("At least one import file is required")
    entries: list[dict[str, Any]] = []
    total_size = 0
    for index, upload in enumerate(uploads, start=1):
        raw = await upload.read()
        filename = str(upload.filename or f"upload_{index}.xlsx").strip() or f"upload_{index}.xlsx"
        total_size += len(raw)
        temp_path = Path(temp_dir) / filename
        temp_path.write_bytes(raw)
        entries.append(
            {
                "file_name": filename,
                "file_size_bytes": len(raw),
                "path": str(temp_path),
            }
        )
    display_name = entries[0]["file_name"] if len(entries) == 1 else f"{len(entries)} files"
    return entries, display_name, total_size


def _data_health_lineage(template_slug: str) -> dict[str, str]:
    return {
        "query_id": "",
        "semantic_version": "",
        "dataset_version": template_slug,
        "cache_key": "",
        "prompt_version": "deterministic-v2",
    }


def _create_pending_data_health_artifact(
    *,
    org_id: str,
    template_slug: str,
    batch_id: str | None = None,
    dropped_rows: list[dict[str, Any]] | None = None,
    row_counts: dict[str, Any] | None = None,
) -> dict[str, Any]:
    artifact = create_artifact(
        type="data_health",
        tenant_id=org_id,
        title=f"Data Health Report — {template_slug}",
        status="pending",
        summary="Data quality scan is running in the background after import.",
        content_json={
            "template": template_slug,
            "status": "pending",
            "findings": [],
            "detailed_findings": [],
            "data_issues": [],
            "resolved_issues": [],
            "import_context": {
                "source_batch_id": str(batch_id or "").strip() or None,
                "dropped_rows": list(dropped_rows or []),
                "row_counts": dict(row_counts or {}),
            },
        },
        generated_by_capability="orca.data.quality",
        model="deterministic",
        prompt_version="deterministic-v2",
        evidence=[],
        lineage=_data_health_lineage(template_slug),
        created_by="agent:data_quality",
    )
    return artifact.to_dict()


def _launch_post_import_data_quality(
    *,
    org_id: str,
    template_slug: str,
    artifact_id: str,
    sqlite_db_path: str | None = None,
) -> None:
    async def _runner() -> None:
        from agents.data_quality import run_and_create_artifact

        def _work() -> None:
            with request_context_scope(
                RequestContext(
                    org_id=org_id,
                    user_id="agent:data_quality",
                    role="admin",
                    department="",
                )
            ):
                run_and_create_artifact(
                    db_path=sqlite_db_path,
                    tenant_id=org_id,
                    template_slug=template_slug,
                    artifact_id=artifact_id,
                )

        try:
            await asyncio.to_thread(_work)
        except Exception:
            logger.exception("Post-import data quality scan failed for org=%s", org_id)

    asyncio.create_task(_runner())


def _latest_data_health_artifact(org_id: str) -> Any | None:
    for item in list_artifacts(type="data_health", tenant_id=org_id):
        artifact_id = str(item.get("id") or "").strip()
        if not artifact_id:
            continue
        artifact = get_artifact(artifact_id, tenant_id=org_id)
        if artifact is not None:
            return artifact
    return None


def _coerce_data_issue_records(items: list[dict[str, Any]] | None) -> list[dict[str, Any]]:
    out: list[dict[str, Any]] = []
    seen: set[str] = set()
    for item in items or []:
        issue_id = str(item.get("id") or "").strip()
        if not issue_id or issue_id in seen:
            continue
        seen.add(issue_id)
        out.append(dict(item))
    return out


def _build_data_issues_response(
    *,
    org: dict[str, Any],
    artifact: Any | None,
    issue_id: str | None = None,
) -> dict[str, Any]:
    requested_issue_id = str(issue_id or "").strip()
    artifact_content = dict(getattr(artifact, "content", None) or {})
    current_issues = _coerce_data_issue_records(list(artifact_content.get("data_issues") or []))
    resolved_issues = _coerce_data_issue_records(list(artifact_content.get("resolved_issues") or []))
    readiness_issues = _coerce_data_issue_records(build_readiness_data_issues(org))

    merged_current: dict[str, dict[str, Any]] = {}
    for item in current_issues + readiness_issues:
        merged_current.setdefault(str(item.get("id") or ""), item)
    merged_resolved: dict[str, dict[str, Any]] = {
        str(item.get("id") or ""): item for item in resolved_issues
    }
    for item in readiness_issues:
        merged_resolved.pop(str(item.get("id") or ""), None)

    issues_out = [item for key, item in merged_current.items() if key]
    resolved_out = [item for key, item in merged_resolved.items() if key]

    if requested_issue_id:
        issues_out = [item for item in issues_out if str(item.get("id") or "") == requested_issue_id]
        resolved_out = [item for item in resolved_out if str(item.get("id") or "") == requested_issue_id]

    severity_rank = {"critical": 0, "high": 1, "medium": 2, "low": 3}
    issues_out.sort(key=lambda item: (severity_rank.get(str(item.get("severity") or ""), 99), str(item.get("title") or "")))
    resolved_out.sort(key=lambda item: (severity_rank.get(str(item.get("severity") or ""), 99), str(item.get("title") or "")))

    return {
        "issues": issues_out,
        "resolved_issues": resolved_out,
        "artifact_id": str(getattr(artifact, "id", "") or "") or None,
        "artifact_status": str(getattr(artifact, "status", "") or ""),
        "checked_at": str(artifact_content.get("checked_at") or utcnow_iso()),
    }


def _member_response_payload(member: dict[str, Any]) -> dict[str, Any]:
    payload = dict(member)
    payload["invite_pending"] = bool(member.get("invite_token"))
    return payload


def _invite_response_payload(*, invite_token: str, invited_at: str) -> dict[str, str]:
    invite_hash = hashlib.sha256(invite_token.encode("utf-8")).hexdigest()[:24]
    return {
        "invite_id": f"invite_{invite_hash}",
        "invited_at": invited_at,
        "expires_at": invite_expires_at(invited_at) or utcnow_iso(),
    }


def _append_membership_audit_log(*, org_id: str, user_id: str, user_role: str, action: str, source: str) -> None:
    store = _ops_store()
    store.ensure_tables()
    store.append_audit_log(
        {
            "tenant_id": org_id,
            "user_id": user_id,
            "user_role": user_role,
            "action": action,
            "source": source,
            "created_at": utcnow_iso(),
        }
    )


def _send_supabase_email_invite(*, email: str, org_id: str, role: str, invite_token: str) -> None:
    supabase_url = str(settings.SUPABASE_URL or "").strip().rstrip("/")
    service_role_key = str(settings.SUPABASE_SERVICE_ROLE_KEY or "").strip()
    if not supabase_url or not service_role_key:
        logger.info("Skipping Supabase invite delivery for email=%s because auth admin config is incomplete", email)
        return

    payload = {
        "email": email,
        "data": {
            "org_id": org_id,
            "role": role,
            "invite_token": invite_token,
        },
    }
    headers = {
        "apikey": service_role_key,
        "Authorization": f"Bearer {service_role_key}",
        "Content-Type": "application/json",
    }
    with httpx.Client(timeout=10.0) as client:
        response = client.post(f"{supabase_url}/auth/v1/invite", headers=headers, json=payload)
        response.raise_for_status()


@router.get("/api/orgs/current", response_model=OrgSummaryResponse)
async def current_org(request: Request):
    access_context = await _build_access_context(request)
    org = await asyncio.to_thread(get_org, str(access_context.get("org_id") or "default"))
    if not org:
        # Auto-provision for JWT users whose org record was never created (e.g.
        # signup during a backend outage that prevented post-signup sync).
        from auth import AuthPrincipal
        principal = getattr(request.state, "auth_principal", None)
        if isinstance(principal, AuthPrincipal):
            from routers.auth import _auto_provision_org_for_principal
            payload = await asyncio.to_thread(_auto_provision_org_for_principal, principal)
            return OrgSummaryResponse(**payload)
        raise HTTPException(status_code=404, detail="Organization not found")
    org = dict(org)
    org["role"] = str(access_context.get("role") or "")
    return OrgSummaryResponse(**org)


@router.get("/api/orgs/current/features", response_model=OrgFeatureSettingsResponse)
async def current_org_features(request: Request):
    access_context = await _build_access_context(request)
    org_id = str(access_context.get("org_id") or "default")
    org = await asyncio.to_thread(get_org, org_id)
    return _build_org_feature_settings_payload(org_id=org_id, org=org)


@router.patch("/api/orgs/current/features/web-search", response_model=OrgFeatureSettingsResponse)
async def update_current_org_web_search_feature(
    req: OrgFeatureSettingUpdateRequest,
    access_context: dict[str, Any] = Depends(_require_admin_role),
):
    org_id = str(access_context.get("org_id") or "default")
    org = await asyncio.to_thread(get_org, org_id)
    current_state = resolve_web_search_feature_state(org_id=org_id, org=org)
    if not settings.WEB_SEARCH_AGENT_ENABLED:
        raise HTTPException(status_code=503, detail="Web search is disabled for this deployment")
    if not current_state.get("allowed"):
        raise HTTPException(status_code=403, detail=current_state.get("locked_reason") or "Current workspace tier does not allow web search")
    await asyncio.to_thread(
        upsert_feature_setting,
        FEATURE_KEY_WEB_SEARCH,
        enabled=req.enabled,
        org_id=org_id,
        updated_by=str(access_context.get("user_id") or "system"),
    )
    refreshed_org = await asyncio.to_thread(get_org, org_id)
    return _build_org_feature_settings_payload(org_id=org_id, org=refreshed_org)


@router.patch("/api/orgs/current/features/ai-excel-import", response_model=OrgFeatureSettingsResponse)
async def update_current_org_ai_excel_import_feature(
    req: OrgFeatureSettingUpdateRequest,
    access_context: dict[str, Any] = Depends(_require_admin_role),
):
    org_id = str(access_context.get("org_id") or "default")
    org = await asyncio.to_thread(get_org, org_id)
    current_state = resolve_ai_excel_import_feature_state(org_id=org_id, org=org)
    if not settings.AI_EXCEL_IMPORT_ENABLED:
        raise HTTPException(status_code=503, detail="AI Excel Import is disabled for this deployment")
    if not current_state.get("allowed"):
        raise HTTPException(status_code=403, detail=current_state.get("locked_reason") or "Current workspace tier does not allow AI Excel Import")
    await asyncio.to_thread(
        upsert_feature_setting,
        FEATURE_KEY_AI_EXCEL_IMPORT,
        enabled=req.enabled,
        org_id=org_id,
        updated_by=str(access_context.get("user_id") or "system"),
    )
    refreshed_org = await asyncio.to_thread(get_org, org_id)
    return _build_org_feature_settings_payload(org_id=org_id, org=refreshed_org)


@router.post("/api/orgs/current/activate", response_model=OrgActivationResponse)
async def activate_current_org(req: OrgActivationRequest, request: Request):
    """Redeem an activation key and promote the calling user to admin.

    Accessible by any authenticated role including 'trial'.
    Returns the updated org tier/plan on success.
    """
    access_context = await _build_access_context(request)
    org_id = str(access_context.get("org_id") or "default")
    user_id = str(access_context.get("user_id") or "")
    user_email = ""
    principal = getattr(request.state, "auth_principal", None)
    if principal is not None:
        user_email = str(getattr(principal, "email", "") or "")

    key = str(req.key or "").strip().upper()

    # Format check
    import re as _re
    if not _re.match(r"^ORCA-(STARTER|GROWTH|BUSINESS)-[A-HJ-NP-Z2-9]{8}$", key):
        raise HTTPException(status_code=400, detail="Invalid activation key format")

    # Lookup (unredeemed)
    key_row = await asyncio.to_thread(validate_key, key)
    if key_row is None:
        # Distinguish "redeemed" from "not found"
        existing = await asyncio.to_thread(lookup_key, key)
        if existing is not None:
            raise HTTPException(status_code=409, detail="Activation key has already been redeemed")
        raise HTTPException(status_code=404, detail="Activation key not found")

    # issued_to_email mismatch check
    issued_to = str(key_row.get("issued_to_email") or "").strip().lower()
    if issued_to and user_email and issued_to != user_email.lower():
        raise HTTPException(status_code=403, detail="This activation key was issued to a different email address")

    try:
        redeemed = await asyncio.to_thread(
            redeem_key,
            key=key,
            org_id=org_id,
            user_id=user_id,
            user_email=user_email,
        )
    except ValueError as exc:
        msg = str(exc)
        if msg == "already_redeemed":
            raise HTTPException(status_code=409, detail="Activation key has already been redeemed") from exc
        if msg == "email_mismatch":
            raise HTTPException(status_code=403, detail="This activation key was issued to a different email address") from exc
        raise HTTPException(status_code=404, detail="Activation key not found") from exc

    tier = str(redeemed.get("tier") or "starter").lower()
    from activation import TIER_SEAT_LIMITS
    seat_limit = TIER_SEAT_LIMITS.get(tier, 3)
    features = TIER_FEATURES.get(tier, [])

    # Paid workspaces start with an empty RAG corpus: purge any trial-only sample
    # docs so the activated user only sees documents they upload themselves.
    # Best-effort — never block activation.
    try:
        from document_store import delete_sample_corpus_docs

        await asyncio.to_thread(delete_sample_corpus_docs, org_id)
    except Exception:
        pass

    # Subscription detail email (transactional, best-effort — never block activation).
    if user_email:
        try:
            org = await asyncio.to_thread(get_org, org_id)
            from notifications import send_subscription_welcome

            await asyncio.to_thread(
                send_subscription_welcome,
                org=org or {"org_id": org_id},
                user_id=user_id,
                user_email=user_email,
                tier=tier,
            )
        except Exception:
            pass

    return OrgActivationResponse(
        org_id=org_id,
        tier=tier,
        seat_limit=seat_limit,
        plan="active",
        activated_at=str(redeemed.get("redeemed_at") or utcnow_iso()),
        features=features,
    )


@router.get("/api/orgs/current/readiness", response_model=OrgReadinessResponse)
async def current_org_readiness(request: Request):
    if settings.PUBLIC_DEMO_MODE:
        return OrgReadinessResponse(**build_org_readiness(None, public_demo_mode=True))

    access_context = await _build_access_context(request)
    org = await asyncio.to_thread(get_org, str(access_context.get("org_id") or "default"))
    if not org:
        raise HTTPException(status_code=404, detail="Organization not found")
    payload = await asyncio.to_thread(build_org_readiness, org)
    return OrgReadinessResponse(**payload)


@router.get("/api/orgs/current/dashboard", response_model=OrgDashboardResponse)
async def current_org_dashboard(
    access_context: dict[str, Any] = Depends(_require_authenticated_access),
):
    role = str(access_context.get("role") or "").strip().lower()
    if role == "trial":
        raise HTTPException(status_code=402, detail="Activation required")
    org_id = str(access_context.get("org_id") or "default")
    org = await asyncio.to_thread(get_org, org_id)
    if not org:
        raise HTTPException(status_code=404, detail="Organization not found")

    def _build() -> dict[str, Any]:
        with request_context_scope(
            RequestContext(
                org_id=org_id,
                user_id=str(access_context.get("user_id") or "anonymous"),
                role=str(access_context.get("role") or ""),
                department=str(access_context.get("department") or ""),
            )
        ):
            return build_dashboard(org, access_context)

    payload = await asyncio.to_thread(_build)
    return OrgDashboardResponse(**payload)


@router.post("/api/orgs/current/investigations")
async def current_org_investigations(
    body: OrgInvestigationRequest,
    access_context: dict[str, Any] = Depends(_require_authenticated_access),
):
    role = str(access_context.get("role") or "").strip().lower()
    if role == "trial":
        raise HTTPException(status_code=402, detail="Activation required")
    if not body.metric or not body.period:
        raise HTTPException(status_code=400, detail="metric and period are required")
    org_id = str(access_context.get("org_id") or "default")
    org = await asyncio.to_thread(get_org, org_id)
    if not org:
        raise HTTPException(status_code=404, detail="Organization not found")

    from agents.investigation import run_and_create_artifact
    from workspace_dataset import resolve_workspace_db_path

    db_path = resolve_workspace_db_path(str(settings.DB_PATH or ""), org_id)

    def _run() -> dict[str, Any]:
        with request_context_scope(
            RequestContext(
                org_id=org_id,
                user_id=str(access_context.get("user_id") or "anonymous"),
                role=str(access_context.get("role") or ""),
                department=str(access_context.get("department") or ""),
            )
        ):
            return run_and_create_artifact(
                metric=body.metric, period=body.period, db_path=db_path, tenant_id=org_id
            )

    result = await asyncio.to_thread(_run)
    if "error" in result:
        raise HTTPException(status_code=404, detail=result["error"])
    return result


@router.get("/api/orgs/current/data-issues", response_model=OrgDataIssuesResponse)
async def current_org_data_issues(
    access_context: dict[str, Any] = Depends(_require_admin_role),
):
    org_id = str(access_context.get("org_id") or "default")
    org = await asyncio.to_thread(get_org, org_id)
    if not org:
        raise HTTPException(status_code=404, detail="Organization not found")
    artifact = await asyncio.to_thread(_latest_data_health_artifact, org_id)
    payload = await asyncio.to_thread(
        _build_data_issues_response,
        org=org,
        artifact=artifact,
    )
    return OrgDataIssuesResponse(**payload)


@router.post("/api/orgs/current/data-issues/recheck", response_model=OrgDataIssuesResponse)
async def current_org_data_issues_recheck(
    body: DataIssueRecheckRequest,
    access_context: dict[str, Any] = Depends(_require_admin_role),
):
    org_id = str(access_context.get("org_id") or "default")
    org = await asyncio.to_thread(get_org, org_id)
    if not org:
        raise HTTPException(status_code=404, detail="Organization not found")

    from agents.data_quality import run_and_create_artifact

    template_slug = str(org.get("industry") or org.get("setup_template") or "heavy_industry").strip() or "heavy_industry"
    sqlite_db_path = str(org.get("active_sqlite_db_path") or "").strip() or None
    result = await asyncio.to_thread(
        run_and_create_artifact,
        db_path=sqlite_db_path,
        tenant_id=org_id,
        template_slug=template_slug,
    )
    artifact = await asyncio.to_thread(get_artifact, str(result.get("id") or ""), tenant_id=org_id)
    payload = await asyncio.to_thread(
        _build_data_issues_response,
        org=org,
        artifact=artifact,
        issue_id=str(body.issue_id or "").strip() or None,
    )
    return OrgDataIssuesResponse(**payload)


@router.get("/api/orgs/current/setup", response_model=OrgSetupStateResponse)
async def current_org_setup_state(
    access_context: dict[str, Any] = Depends(_require_admin_role),
):
    payload = await asyncio.to_thread(get_org_setup_state, str(access_context.get("org_id") or "default"))
    return OrgSetupStateResponse(**payload)


@router.patch("/api/orgs/current/setup", response_model=OrgSetupStateResponse)
async def update_current_org_setup_state(
    req: OrgSetupStateUpdateRequest,
    access_context: dict[str, Any] = Depends(_require_admin_role),
):
    payload = await asyncio.to_thread(
        update_org_setup_state,
        org_id=str(access_context.get("org_id") or "default"),
        setup_step=str(req.setup_step or "").strip() or None,
        setup_template=str(req.setup_template or "").strip() or None,
        onboarding_completed=req.onboarding_completed,
    )
    return OrgSetupStateResponse(**payload)


@router.patch("/api/orgs/current", response_model=OrgSummaryResponse)
async def update_current_org(
    req: OrgProfileUpdateRequest,
    access_context: dict[str, Any] = Depends(_require_admin_role),
):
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
async def update_current_org_vn_tax(
    req: VnTaxUpdateRequest,
    access_context: dict[str, Any] = Depends(_require_admin_role),
):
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
async def current_org_members(access_context: dict[str, Any] = Depends(_require_admin_role)):
    members = await asyncio.to_thread(list_org_members, str(access_context.get("org_id") or "default"))
    return [OrgMemberRecord(**_member_response_payload(member)) for member in members]


@router.post("/api/orgs/current/members", response_model=OrgMemberRecord)
async def create_current_org_member(
    req: OrgMemberCreateRequest,
    access_context: dict[str, Any] = Depends(_require_admin_role),
):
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
    return OrgMemberRecord(**_member_response_payload(member))


@router.post("/api/orgs/current/members/invite", response_model=OrgMemberInviteResponse)
async def invite_current_org_member(
    req: OrgMemberInviteRequest,
    access_context: dict[str, Any] = Depends(_require_admin_role),
):
    org_id = str(access_context.get("org_id") or "default")
    normalized_email = str(req.email or "").strip().lower()
    if "@" not in normalized_email:
        raise HTTPException(status_code=400, detail="Valid invite email is required")

    seat_payload = seat_limit_status(org_id, prospective_user_id=normalized_email)
    if not seat_payload.get("allowed"):
        _raise_plan_limit_http(seat_payload)

    invite_token = secrets.token_urlsafe(24)
    try:
        member = await asyncio.to_thread(
            invite_org_member,
            org_id=org_id,
            email=normalized_email,
            role=req.role,
            invited_by=str(access_context.get("user_id") or ""),
            invite_token=invite_token,
        )
        await asyncio.to_thread(
            _send_supabase_email_invite,
            email=normalized_email,
            org_id=org_id,
            role=req.role,
            invite_token=invite_token,
        )
        await asyncio.to_thread(
            _append_membership_audit_log,
            org_id=org_id,
            user_id=str(access_context.get("user_id") or ""),
            user_role=str(access_context.get("role") or ""),
            action="member.invited",
            source="members_invite",
        )
    except ValueError as exc:
        raise HTTPException(status_code=409, detail=str(exc)) from exc
    except httpx.HTTPError as exc:
        logger.exception("Failed to deliver Supabase invite for org_id=%s email=%s", org_id, normalized_email)
        raise HTTPException(status_code=502, detail="Failed to send invite email") from exc
    invited_at = str(member.get("invited_at") or utcnow_iso())
    return OrgMemberInviteResponse(**_invite_response_payload(invite_token=invite_token, invited_at=invited_at))


@router.post("/api/orgs/current/template", response_model=OrgTemplateApplyResponse)
async def apply_current_org_template(
    req: OrgTemplateApplyRequest,
    access_context: dict[str, Any] = Depends(_require_admin_role),
):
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
    access_context: dict[str, Any] = Depends(_require_admin_role),
    description: str = Form(""),
    mapping_plan_id: str = Form(""),
    mapping_plan_json: str = Form(""),
    mode: str = Form("replace"),
):
    org = await asyncio.to_thread(get_org, str(access_context.get("org_id") or "default"))
    if not org:
        raise HTTPException(status_code=404, detail="Organization not found")

    uploads = await _multipart_uploads(request)
    if not uploads:
        raise HTTPException(status_code=400, detail="At least one import file is required")

    with tempfile.TemporaryDirectory(prefix="orca-import-preview-") as temp_dir:
        try:
            file_entries, _, _ = await _materialize_upload_entries(uploads, temp_dir=temp_dir)
            edited_plan = _parse_optional_mapping_plan(mapping_plan_json)
            payload = await asyncio.to_thread(
                build_preview_payload,
                file_entries=file_entries,
                template=str(org.get("industry") or "heavy_industry"),
                org_id=str(access_context.get("org_id") or "default"),
                plan=str(org.get("plan") or "trial"),
                description=str(description or ""),
                provided_plan_id=str(mapping_plan_id or "").strip() or None,
                edited_plan=edited_plan,
                enable_ai_mapping=False,
                explicit_ai_request=False,
                mode=str(mode or "replace"),
                sqlite_db_path=str(org.get("active_sqlite_db_path") or "").strip() or None,
                database_url=str(settings.DATABASE_URL or ""),
            )
        except ValueError as exc:
            raise HTTPException(status_code=400, detail=str(exc)) from exc
        except json.JSONDecodeError as exc:
            raise HTTPException(status_code=400, detail=f"Invalid mapping_plan_json: {exc}") from exc
    _, ai_mapping_available, ai_mapping_locked_reason = _resolve_ai_excel_import_runtime_state(
        org_id=str(access_context.get("org_id") or "default"),
        org=org,
        file_count=len(file_entries),
    )
    payload["ai_mapping_available"] = ai_mapping_available
    payload["ai_mapping_locked_reason"] = ai_mapping_locked_reason
    if payload.get("requires_ai_mapping") and not ai_mapping_available:
        payload["suggested_action"] = (
            "upgrade_for_ai_mapping"
            if ai_mapping_locked_reason and "nâng cấp" in ai_mapping_locked_reason.lower()
            else "manual_mapping_review"
        )
    return DataImportPreviewResponse(**payload)


@router.post("/api/orgs/current/data/import-ai-map", response_model=DataImportPreviewResponse)
async def current_org_data_import_ai_map(
    request: Request,
    access_context: dict[str, Any] = Depends(_require_admin_role),
    description: str = Form(""),
    mapping_plan_id: str = Form(""),
    mapping_plan_json: str = Form(""),
    mode: str = Form("replace"),
):
    org_id = str(access_context.get("org_id") or "default")
    org = await asyncio.to_thread(get_org, org_id)
    if not org:
        raise HTTPException(status_code=404, detail="Organization not found")

    uploads = await _multipart_uploads(request)
    if not uploads:
        raise HTTPException(status_code=400, detail="At least one import file is required")

    with tempfile.TemporaryDirectory(prefix="orca-import-ai-map-") as temp_dir:
        try:
            file_entries, _, _ = await _materialize_upload_entries(uploads, temp_dir=temp_dir)
            feature_state, ai_mapping_available, ai_mapping_locked_reason = _resolve_ai_excel_import_runtime_state(
                org_id=org_id,
                org=org,
                file_count=len(file_entries),
            )
            if not settings.AI_EXCEL_IMPORT_ENABLED:
                raise HTTPException(status_code=503, detail="AI Excel Import is disabled for this deployment")
            if not feature_state.get("allowed"):
                raise HTTPException(status_code=403, detail=feature_state.get("locked_reason") or "Current workspace tier does not allow AI Excel Import")
            if not feature_state.get("enabled"):
                raise HTTPException(status_code=403, detail="AI Excel Import đang bị tắt cho workspace này.")
            if not ai_mapping_available:
                raise HTTPException(status_code=422, detail=ai_mapping_locked_reason or "AI Excel Import hiện chưa sẵn sàng cho bộ file này.")

            edited_plan = _parse_optional_mapping_plan(mapping_plan_json)

            # Build MarkItDown sidecar for xlsx files to give AI mapping extra context.
            # Sidecar is capped to 2000 chars in build_import_schema_mapping_prompt.
            # Falls back silently if MarkItDown is disabled or fails.
            xlsx_sidecar = ""
            if settings.MARKITDOWN_ENABLED:
                from document_markdown import convert_upload_to_markdown as _md_convert
                sidecar_parts: list[str] = []
                for fe in file_entries:
                    fe_path = str(fe.get("path") or "")
                    if fe_path.lower().endswith(".xlsx") and fe_path:
                        try:
                            _res = _md_convert(
                                file_path=Path(fe_path),
                                filename=str(fe.get("file_name") or fe_path),
                                mime_type=None,
                                org_id=org_id,
                                purpose="excel_sidecar",
                            )
                            if _res.conversion_status == "converted" and _res.markdown.strip():
                                sidecar_parts.append(_res.markdown.strip())
                        except Exception:
                            pass
                xlsx_sidecar = "\n\n---\n\n".join(sidecar_parts)

            payload = await asyncio.to_thread(
                build_preview_payload,
                file_entries=file_entries,
                template=str(org.get("industry") or "heavy_industry"),
                org_id=org_id,
                plan=str(org.get("plan") or "trial"),
                description=str(description or ""),
                provided_plan_id=str(mapping_plan_id or "").strip() or None,
                edited_plan=edited_plan,
                enable_ai_mapping=True,
                explicit_ai_request=True,
                markdown_sidecar=xlsx_sidecar,
                mode=str(mode or "replace"),
                sqlite_db_path=str(org.get("active_sqlite_db_path") or "").strip() or None,
                database_url=str(settings.DATABASE_URL or ""),
            )
            payload["ai_mapping_available"] = ai_mapping_available
            payload["ai_mapping_locked_reason"] = ai_mapping_locked_reason
        except ValueError as exc:
            raise HTTPException(status_code=400, detail=str(exc)) from exc
        except json.JSONDecodeError as exc:
            raise HTTPException(status_code=400, detail=f"Invalid mapping_plan_json: {exc}") from exc
    return DataImportPreviewResponse(**payload)


@router.post("/api/orgs/current/data/import", response_model=DataImportCommitResponse)
async def current_org_data_import(
    request: Request,
    access_context: dict[str, Any] = Depends(_require_admin_role),
    mapping_plan_id: str = Form(""),
    mapping_plan_json: str = Form(""),
    mode: str = Form("replace"),
):
    org_id = str(access_context.get("org_id") or "default")
    org = await asyncio.to_thread(get_org, org_id)
    if not org:
        raise HTTPException(status_code=404, detail="Organization not found")

    uploads = await _multipart_uploads(request)
    if not uploads:
        raise HTTPException(status_code=400, detail="At least one import file is required")
    template_slug = str(org.get("industry") or "heavy_industry")
    connector = str(settings.DATA_CONNECTOR or "").strip().lower()
    if connector not in {"sqlite", "postgres"}:
        raise HTTPException(status_code=501, detail="Full import commit is currently implemented for SQLite and Postgres workspaces only.")

    with tempfile.TemporaryDirectory(prefix="orca-import-commit-") as temp_dir:
        try:
            file_entries, filename, total_size = await _materialize_upload_entries(uploads, temp_dir=temp_dir)
            parsed_mapping_plan = _parse_optional_mapping_plan(mapping_plan_json)
            preview = await asyncio.to_thread(
                build_preview_payload,
                file_entries=file_entries,
                template=template_slug,
                org_id=org_id,
                plan=str(org.get("plan") or "trial"),
                description="",
                provided_plan_id=str(mapping_plan_id or "").strip() or None,
                edited_plan=parsed_mapping_plan,
                enable_ai_mapping=False,
                explicit_ai_request=False,
                mode=str(mode or "replace"),
                sqlite_db_path=str(org.get("active_sqlite_db_path") or "").strip() or None,
                database_url=str(settings.DATABASE_URL or ""),
            )
            preview_summary = preview.get("summary") if isinstance(preview, dict) else {}
            import_mode = str(mode or "replace").strip().lower() or "replace"
            if import_mode in {"append", "replace_period", "dims_upsert"}:
                # Destructive / dedup-aware modes gate on the specialized preview's
                # can_commit signal rather than raw committable-table count.
                preview_blocked = not bool((preview_summary or {}).get("can_commit"))
                block_code = "preview_blocked_not_committable"
            else:
                # Replace mode keeps the existing partial-import philosophy: block ONLY
                # when zero tables are committable; individual table blocks still allow a
                # partial commit. (Restores the pre-append contract + error code.)
                committable_count = int((preview_summary or {}).get("committable_tables_count") or 0)
                preview_blocked = committable_count == 0
                block_code = "preview_blocked_zero_committable"
            if preview_blocked:
                _capture_import_warning(
                    org_id=org_id,
                    template_slug=template_slug,
                    status_code=422,
                    code=block_code,
                    detail=preview,
                )
                raise HTTPException(status_code=422, detail=preview)
            dataset_db_path = None
            if connector == "sqlite":
                dataset_db_path = (
                    str(org.get("active_sqlite_db_path") or "").strip() or None
                    if import_mode == "append"
                    else build_dataset_db_path(org_id, template_slug, utcnow().strftime("%Y%m%d%H%M%S"))
                )
            result, applied_plan = await asyncio.to_thread(
                commit_with_mapping,
                file_entries=file_entries,
                template=template_slug,
                org_id=org_id,
                plan=str(org.get("plan") or "trial"),
                connector=connector,
                mapping_plan_id=str(mapping_plan_id or "").strip() or None,
                mapping_plan_json=parsed_mapping_plan,
                database_url=str(settings.DATABASE_URL or ""),
                sqlite_db_path=dataset_db_path,
                mode=import_mode,
            )
        except ValueError as exc:
            detail = str(exc)
            if detail.startswith("{"):
                try:
                    parsed_detail = json.loads(detail)
                    _capture_import_warning(
                        org_id=org_id,
                        template_slug=template_slug,
                        status_code=422,
                        code="import_validation_error",
                        detail=parsed_detail,
                    )
                    raise HTTPException(status_code=422, detail=parsed_detail) from exc
                except json.JSONDecodeError:
                    pass
            raise HTTPException(status_code=400, detail=detail) from exc
        except json.JSONDecodeError as exc:
            raise HTTPException(status_code=400, detail=f"Invalid mapping_plan_json: {exc}") from exc
        except Exception as exc:
            if _is_import_schema_mismatch_error(exc):
                mismatch_detail = {
                    "code": "tenant_schema_mismatch",
                    "message": (
                        "Workspace schema is behind the current template. "
                        "Please re-run tenant schema convergence before importing."
                    ),
                    "template_slug": template_slug,
                }
                _capture_import_warning(
                    org_id=org_id,
                    template_slug=template_slug,
                    status_code=409,
                    code="tenant_schema_mismatch",
                    detail=mismatch_detail,
                )
                raise HTTPException(
                    status_code=409,
                    detail=mismatch_detail,
                ) from exc
            raise

    if sum(int(count or 0) for count in (result.tables or {}).values()) == 0:
        zero_rows_detail = {
            "code": "import_committed_zero_rows",
            "message": "Không có dòng dữ liệu hợp lệ nào được nhập. Workspace chưa được đánh dấu đã import.",
            "skipped_tables": applied_plan.get("skipped_tables") or [],
            "dropped_rows": result.dropped_rows or [],
            "dropped_total": int(result.dropped_total or 0),
        }
        _capture_import_warning(
            org_id=org_id,
            template_slug=template_slug,
            status_code=422,
            code="import_committed_zero_rows",
            detail=zero_rows_detail,
        )
        raise HTTPException(
            status_code=422,
            detail=zero_rows_detail,
        )

    if connector == "postgres":
        await asyncio.to_thread(reset_org_dataset_state, org_id=org_id)
    updated_org = await asyncio.to_thread(
        update_org_dataset_state,
        org_id=org_id,
        active_import_batch_id=result.batch_id,
        active_sqlite_db_path=result.db_path if connector == "sqlite" else None,
        active_import_source_path=filename,
        active_imported_at=utcnow_iso(),
    )
    bump_org_cache_version(org_id)
    await asyncio.to_thread(
        update_org_setup_state,
        org_id=org_id,
        setup_step="review",
        setup_template=template_slug,
    )
    if connector == "sqlite":
        await mdm_resolver.load_from_db(result.db_path)
    pending_data_health = _create_pending_data_health_artifact(
        org_id=org_id,
        template_slug=template_slug,
        batch_id=result.batch_id,
        dropped_rows=list(result.dropped_rows or []),
        row_counts=dict(result.tables or {}),
    )
    _launch_post_import_data_quality(
        org_id=org_id,
        template_slug=template_slug,
        artifact_id=str(pending_data_health.get("id") or ""),
        sqlite_db_path=result.db_path if connector == "sqlite" else None,
    )
    from schemas import DataImportDroppedRowsItem, DataImportSkippedTable
    dropped_rows_payload = [
        DataImportDroppedRowsItem(**item)
        for item in (result.dropped_rows or [])
    ]
    skipped_tables_payload = [
        DataImportSkippedTable(
            table=str(s.get("table") or ""),
            reason=str(s.get("reason") or ""),
            missing_columns=list(s.get("missing_columns") or []),
        )
        for s in (applied_plan.get("skipped_tables") or [])
    ]
    skipped_note = ""
    if skipped_tables_payload:
        names = ", ".join(s.table for s in skipped_tables_payload if s.table)
        skipped_note = f"Import một phần: {len(applied_plan.get('imported_tables') or [])} bảng được nhập, {len(skipped_tables_payload)} bảng bị bỏ qua ({names})."
    return DataImportCommitResponse(
        org=OrgSummaryResponse(**(updated_org or org)),
        batch_id=result.batch_id,
        file_name=filename,
        file_size_bytes=total_size,
        template_slug=template_slug,
        imported_tables=result.tables,
        skipped_tables=skipped_tables_payload,
        warnings=result.warnings,
        activated=True,
        notes=[
            "Imported data was written into an org-isolated SQLite mart."
            if connector == "sqlite"
            else "Imported data was loaded into the tenant Postgres schema for this workspace.",
            "Subsequent SQLite queries for this workspace now resolve against the imported mart automatically."
            if connector == "sqlite"
            else "Subsequent Postgres queries for this workspace now resolve against the tenant schema only.",
            *([skipped_note] if skipped_note else []),
            *preview.get("notes", []),
        ],
        dropped_rows=dropped_rows_payload,
        dropped_total=result.dropped_total,
        mapping_plan_id=str(applied_plan.get("plan_id") or "") or None,
        data_health_status="pending",
        data_health_artifact_id=str(pending_data_health.get("id") or "") or None,
    )


@router.post("/api/orgs/current/data/rollback", response_model=DataImportRollbackResponse)
async def current_org_data_rollback(
    rollback_request: DataImportRollbackRequest,
    access_context: dict[str, Any] = Depends(_require_admin_role),
):
    org_id = str(access_context.get("org_id") or "default")
    org = await asyncio.to_thread(get_org, org_id)
    if not org:
        raise HTTPException(status_code=404, detail="Organization not found")

    connector = str(settings.DATA_CONNECTOR or "").strip().lower()
    if connector not in {"sqlite", "postgres"}:
        raise HTTPException(status_code=501, detail="Workspace rollback is currently implemented for SQLite and Postgres only.")

    template_slug = str(org.get("industry") or "heavy_industry")
    try:
        result = await asyncio.to_thread(
            rollback_replace_period_batch,
            org_id=org_id,
            template=template_slug,
            sqlite_db_path=str(org.get("active_sqlite_db_path") or "").strip() or None,
            database_url=str(settings.DATABASE_URL or ""),
            batch_id=str(rollback_request.batch_id or "").strip() or None,
        )
    except RollbackBlockedError as exc:
        raise HTTPException(status_code=exc.status_code, detail=exc.detail) from exc

    updated_org = await asyncio.to_thread(
        update_org_dataset_state,
        org_id=org_id,
        active_import_batch_id=result.batch_id,
        active_sqlite_db_path=result.db_path if connector == "sqlite" else None,
        active_import_source_path=f"rollback:{result.rolled_back_batch_id}",
        active_imported_at=utcnow_iso(),
    )
    bump_org_cache_version(org_id)
    return DataImportRollbackResponse(
        org=OrgSummaryResponse(**(updated_org or org)),
        batch_id=result.batch_id,
        rolled_back_batch_id=result.rolled_back_batch_id,
        template_slug=template_slug,
        restored_tables=result.restored_tables,
        notes=result.notes,
    )


@router.get("/api/orgs/current/data-coverage")
async def current_org_data_coverage(access_context: dict[str, Any] = Depends(_require_admin_role)):
    """D.2 (P1): capability map — column-level coverage + which starter questions are answerable.

    Lưu ý #2 compliance: 'answerable' only when all source tables have ≥1 non-null value
    in every required column. Table with rows but all-NULL required columns → locked.
    """
    from readiness import get_populated_tables_map, get_column_coverage_map
    import json as _json
    from pathlib import Path as _Path
    from sql_engine import _table_label_vi

    org_id = str(access_context.get("org_id") or "default")
    org = await asyncio.to_thread(get_org, org_id)
    if not org:
        raise HTTPException(status_code=404, detail="Organization not found")

    template_slug = str(org.get("industry") or "").strip()
    if not template_slug:
        return {"tables": {}, "questions": []}

    active_db_path = str(org.get("active_sqlite_db_path") or "")

    tables_populated, column_coverage = await asyncio.gather(
        asyncio.to_thread(
            get_populated_tables_map,
            org_id=org_id,
            template_slug=template_slug,
            active_sqlite_db_path=active_db_path,
        ),
        asyncio.to_thread(
            get_column_coverage_map,
            org_id=org_id,
            template_slug=template_slug,
            active_sqlite_db_path=active_db_path,
        ),
    )

    def _table_effectively_populated(table_name: str) -> bool:
        return bool(tables_populated.get(table_name))

    metric_required_columns: dict[str, dict[str, list[str]]] = {
        "oee": {"fact_production_run": ["planned_qty", "actual_qty", "run_time_minutes"], "dim_machine": ["machine_code"]},
        "production_yield": {"fact_production_run": ["planned_qty", "actual_qty"]},
        "downtime_hours_by_reason": {"fact_downtime": ["machine_code", "incident_date", "duration_minutes"]},
        "mtbf_hours": {"fact_downtime": ["duration_minutes", "reason_code"], "fact_production_run": ["run_time_minutes"]},
        "mttr_hours": {"fact_downtime": ["duration_minutes", "reason_code"]},
        "defect_rate": {"fact_production_run": ["actual_qty", "defect_qty"]},
        "defect_by_reason": {"fact_production_run": ["actual_qty", "defect_qty", "defect_reason"]},
        "inventory_on_hand_days": {"fact_inventory_on_hand": ["sku", "qty_on_hand"], "fact_production_run": ["sku", "actual_qty"]},
        "wip_value": {"fact_inventory_on_hand": ["qty_wip", "unit_cost"]},
        "sales_revenue": {"fact_sales_order": ["revenue"]},
        "gross_margin_by_sku": {"fact_sales_order": ["revenue", "cogs"], "dim_product": ["sku"]},
        "sales_by_customer": {"fact_sales_order": ["customer_code", "revenue"], "dim_customer": ["customer_code"]},
        "sales_by_channel": {"fact_sales_order": ["channel", "revenue"]},
        "otd_pct": {"fact_sales_order": ["promised_date", "actual_ship_date"]},
        "late_order_rate": {"fact_sales_order": ["promised_date", "actual_ship_date"]},
        "order_lead_time_days": {"fact_sales_order": ["order_date", "actual_ship_date"]},
        "production_lead_time_days": {"fact_production_run": ["planned_qty", "run_time_minutes", "setup_minutes"]},
        "ar_days_outstanding": {"fact_ar_aging": ["days_outstanding"], "fact_invoice": ["invoice_id"], "dim_customer": ["customer_code"]},
    }

    def _table_ready_for_metric(metric_id: str, table_name: str) -> bool:
        if not tables_populated.get(table_name):
            return False
        required = metric_required_columns.get(metric_id, {}).get(table_name, [])
        if not required:
            return True
        coverage = column_coverage.get(table_name) or {}
        return all(bool(coverage.get(column)) for column in required)

    # Load starter questions and metrics to compute answerable/locked
    templates_dir = _Path(__file__).resolve().parents[2] / "templates"
    questions_raw: list[dict] = []
    try:
        q_path = templates_dir / template_slug / "starter_questions.json"
        if q_path.exists():
            _q_doc = _json.loads(q_path.read_text(encoding="utf-8"))
            if isinstance(_q_doc, dict):
                questions_raw = _q_doc.get("questions") or []
            elif isinstance(_q_doc, list):
                questions_raw = _q_doc
    except Exception:
        pass

    metrics_by_id: dict[str, list[str]] = {}
    try:
        import yaml as _yaml
        m_path = templates_dir / template_slug / "metrics.yml"
        if m_path.exists():
            m_data = _yaml.safe_load(m_path.read_text(encoding="utf-8")) or {}
            for m in m_data.get("metrics", []):
                mid = str(m.get("id") or m.get("name") or "").strip()
                if mid:
                    metrics_by_id[mid] = [str(t) for t in (m.get("source_tables") or [])]
    except Exception:
        pass

    questions_out = []
    for q in questions_raw:
        q_id = str(q.get("id") or "").strip()
        q_text = str(q.get("question") or q.get("text") or "").strip()
        expected_metric = str(q.get("expected_metric") or "").strip()
        mode = str(q.get("mode") or "").strip().lower()
        if mode == "document_lookup" or not expected_metric:
            questions_out.append({"id": q_id, "text": q_text, "status": "answerable", "needs_tables": [], "needs_tables_labels": []})
            continue
        source_tables = metrics_by_id.get(expected_metric, [])
        # Metric-aware gate: require only the runtime columns used by this metric.
        needs_tables = [t for t in source_tables if not _table_ready_for_metric(expected_metric, t)]
        needs_tables_labels = [_table_label_vi(template_slug, t) for t in needs_tables]
        status = "locked" if needs_tables else "answerable"
        questions_out.append({
            "id": q_id,
            "text": q_text,
            "status": status,
            "needs_tables": needs_tables,
            "needs_tables_labels": needs_tables_labels,  # human-readable, no technical table names shown
        })

    # Add column-level coverage detail to the tables payload
    tables_with_coverage = {
        t: {
            "populated": tables_populated.get(t, False),
            "effectively_populated": _table_effectively_populated(t),
            "null_required_columns": [
                col for col, has_data in (column_coverage.get(t) or {}).items() if not has_data
            ],
        }
        for t in tables_populated
    }

    return {"tables": tables_populated, "tables_coverage": tables_with_coverage, "questions": questions_out}


@router.get("/api/orgs/current/definitions", response_model=OrgDefinitionsResponse)
async def current_org_definitions(access_context: dict[str, Any] = Depends(_require_admin_role)):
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
async def update_current_org_definitions(
    req: OrgDefinitionsUpdateRequest,
    access_context: dict[str, Any] = Depends(_require_admin_role),
):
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
async def definitions_auto_suggest(
    req: DefinitionsAutoSuggestRequest,
    access_context: dict[str, Any] = Depends(_require_admin_role),
):
    """LLM-based column description generator (F4.3).

    Uses the configured saving-tier model to suggest a business-friendly description for a given
    table.column, optionally seeded with up to 5 sample values.
    Rate limit: 50 calls/org/day enforced via usage_metrics.
    Degrades to an empty suggestion when OPENAI_API_KEY is absent.
    """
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
            return generate_text_sync(
                kind="definitions_auto_suggest",
                system_prompt="",
                user_prompt=prompt,
                temperature=0.3,
                force_model=settings.SAVING_MODEL,
                max_output_tokens=150,
            )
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
async def get_current_org_semantic(access_context: dict[str, Any] = Depends(_require_admin_role)):
    """C4.1 — Return latest semantic override YAML + version history."""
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
async def put_current_org_semantic(
    req: SemanticOverrideSaveRequest,
    access_context: dict[str, Any] = Depends(_require_admin_role),
):
    """Legacy semantic override writes are retired in favor of org_memory."""
    raise HTTPException(
        status_code=410,
        detail=(
            "Legacy semantic override writes are retired. "
            "Use /api/org-memory for glossary and approved term management."
        ),
    )


@router.get("/api/orgs/current/export", response_model=OrgDataExportResponse)
async def current_org_export(
    mask_pii: bool = False,
    access_context: dict[str, Any] = Depends(_require_admin_role),
):
    export = await asyncio.to_thread(
        export_org_bundle,
        org_id=str(access_context.get("org_id") or "default"),
        mask_pii=bool(mask_pii),
    )
    return OrgDataExportResponse(**export)


@router.delete("/api/orgs/current", response_model=OrgDeleteResponse)
async def current_org_delete(access_context: dict[str, Any] = Depends(_require_admin_role)):
    deleted = await asyncio.to_thread(
        delete_org_bundle,
        org_id=str(access_context.get("org_id") or "default"),
    )
    return OrgDeleteResponse(**deleted)


_ALLOWED_RAG_EXTENSIONS = {".txt", ".md", ".csv", ".pdf", ".docx", ".pptx", ".xlsx"}


@router.post("/api/orgs/current/documents", response_model=OrgDocumentUploadResponse)
async def upload_current_org_document(
    file: UploadFile = File(...),
    access_context: dict[str, Any] = Depends(_require_admin_role),
):
    """#2b — Upload a RAG document into the org's tenant corpus."""
    from document_store import RagDocLimitError, detect_structured_data_nudge, ingest_document

    org_id = str(access_context.get("org_id") or "default")
    suffix = Path(str(file.filename or "")).suffix.lower()
    if suffix not in _ALLOWED_RAG_EXTENSIONS:
        raise HTTPException(
            status_code=400,
            detail=f"Định dạng file không hỗ trợ. Chỉ chấp nhận: {', '.join(sorted(_ALLOWED_RAG_EXTENSIONS))}.",
        )

    raw = await file.read()
    filename = str(file.filename or "upload").strip()
    title = Path(filename).stem.replace("_", " ").replace("-", " ")

    with tempfile.NamedTemporaryFile(delete=False, suffix=suffix) as tmp:
        tmp.write(raw)
        tmp_path = tmp.name

    structured_nudge = await asyncio.to_thread(detect_structured_data_nudge, tmp_path, filename)

    try:
        result = await asyncio.to_thread(
            ingest_document,
            tmp_path,
            title=title,
            metadata={
                "source": "user_upload",
                "file_size_bytes": len(raw),
                "original_filename": filename,
            },
            tenant_id=org_id,
        )
    except RagDocLimitError as exc:
        raise HTTPException(status_code=402, detail=str(exc)) from exc
    except ValueError as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc
    finally:
        Path(tmp_path).unlink(missing_ok=True)

    telemetry = getattr(result, "telemetry", {}) or {}
    warnings = [
        str(item).strip()
        for item in (telemetry.get("warnings") or [])
        if str(item).strip()
    ]

    return OrgDocumentUploadResponse(
        doc_id=result.doc_id,
        title=result.title,
        doc_type=result.doc_type,
        chunks=result.chunks,
        conversion_status=str(telemetry.get("conversion_status") or ""),
        conversion_warning=warnings[0] if warnings else "",
        parser_used=str(telemetry.get("parser_used") or ""),
        page_count=int(telemetry.get("page_count") or 0),
        sheet_count=int(telemetry.get("sheet_count") or 0),
        slide_count=int(telemetry.get("slide_count") or 0),
        table_count=int(telemetry.get("table_count") or 0),
        checksum=str(telemetry.get("checksum") or ""),
        idempotent=bool(telemetry.get("idempotent")),
        duplicate_of_doc_id=str(telemetry.get("duplicate_of_doc_id") or ""),
        warnings=warnings,
        upload_hints=[structured_nudge] if structured_nudge else [],
    )


@router.post("/api/orgs/current/documents/from-url", response_model=OrgDocumentUploadResponse)
async def add_current_org_document_from_url(
    req: OrgDocumentFromUrlRequest,
    access_context: dict[str, Any] = Depends(_require_admin_role),
):
    """Ingest a web URL as a standalone RAG document. The URL is scraped to markdown
    by a self-hosted Firecrawl, then ingested through the same pipeline as a file
    upload — so it counts against the org's per-tier RAG doc limit identically."""
    if not settings.FIRECRAWL_ENABLED:
        raise HTTPException(status_code=403, detail="Tính năng thêm tài liệu từ URL đang tắt.")
    from document_store import RagDocLimitError, ingest_document
    from firecrawl_client import FirecrawlError, FirecrawlUnavailable, scrape_url

    org_id = str(access_context.get("org_id") or "default")
    url = str(req.url or "").strip()
    if not url:
        raise HTTPException(status_code=400, detail="Thiếu URL.")

    try:
        scraped = await asyncio.to_thread(scrape_url, url)
    except FirecrawlUnavailable as exc:
        raise HTTPException(status_code=503, detail=str(exc)) from exc
    except FirecrawlError as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc

    with tempfile.NamedTemporaryFile(delete=False, suffix=".md", mode="w", encoding="utf-8") as tmp:
        tmp.write(scraped.markdown)
        tmp_path = tmp.name

    try:
        result = await asyncio.to_thread(
            ingest_document,
            tmp_path,
            title=scraped.title,
            doc_type="webpage",
            metadata={"source": "web_url", "source_url": scraped.source_url},
            tenant_id=org_id,
        )
    except RagDocLimitError as exc:
        raise HTTPException(status_code=402, detail=str(exc)) from exc
    except ValueError as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc
    finally:
        Path(tmp_path).unlink(missing_ok=True)

    telemetry = getattr(result, "telemetry", {}) or {}
    warnings = [
        str(item).strip()
        for item in (telemetry.get("warnings") or [])
        if str(item).strip()
    ]

    return OrgDocumentUploadResponse(
        doc_id=result.doc_id,
        title=result.title,
        doc_type=result.doc_type,
        chunks=result.chunks,
        conversion_status=str(telemetry.get("conversion_status") or ""),
        conversion_warning=warnings[0] if warnings else "",
        parser_used=str(telemetry.get("parser_used") or ""),
        page_count=int(telemetry.get("page_count") or 0),
        sheet_count=int(telemetry.get("sheet_count") or 0),
        slide_count=int(telemetry.get("slide_count") or 0),
        table_count=int(telemetry.get("table_count") or 0),
        checksum=str(telemetry.get("checksum") or ""),
        idempotent=bool(telemetry.get("idempotent")),
        duplicate_of_doc_id=str(telemetry.get("duplicate_of_doc_id") or ""),
        warnings=warnings,
    )


@router.get("/api/orgs/current/documents", response_model=list[OrgDocumentRecord])
async def list_current_org_documents(
    access_context: dict[str, Any] = Depends(_require_admin_role),
):
    """#2b — List RAG documents uploaded to the org's tenant corpus."""
    from document_store import list_documents

    org_id = str(access_context.get("org_id") or "default")
    docs = await asyncio.to_thread(list_documents, org_id)
    return [OrgDocumentRecord(**d) for d in docs]


@router.delete("/api/orgs/current/documents/{doc_id}", status_code=204)
async def delete_current_org_document(
    doc_id: str,
    access_context: dict[str, Any] = Depends(_require_admin_role),
):
    """#2b — Delete a RAG document and its chunks from the org's tenant corpus."""
    from document_store import delete_document

    org_id = str(access_context.get("org_id") or "default")
    deleted = await asyncio.to_thread(delete_document, org_id, doc_id)
    if not deleted:
        raise HTTPException(status_code=404, detail="Tài liệu không tìm thấy trong workspace này.")


@router.post("/api/orgs/current/audit/prune")
async def current_org_audit_prune(
    dry_run: bool = False,
    access_context: dict[str, Any] = Depends(_require_admin_role),
):
    """C7.6 — Prune audit_log rows older than the org's retention window (floor: 90 days)."""
    result = await asyncio.to_thread(
        prune_audit_log,
        org_id=str((access_context or {}).get("org_id") or "default"),
        dry_run=bool(dry_run),
    )
    return result
