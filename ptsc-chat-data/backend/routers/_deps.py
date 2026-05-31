"""Cross-cutting request gates: auth, rate limit, quota, plan enforcement.

Used by query, orgs, billing, feedback, sessions routers. Re-exported
from `main.py` for backward compatibility (tests patch `main._RATE_LIMIT_EVENTS`,
`main._extract_forwarded_ip`).
"""

from __future__ import annotations

import asyncio
import hmac
import sqlite3
from collections import defaultdict, deque
from datetime import datetime, timezone
from typing import Any

from fastapi import HTTPException, Request

from auth import AuthPrincipal, get_header_value
from billing import maybe_send_usage_warning
from config import settings
from learning_store import ensure_learning_tables
from operational_store import OperationalStore
import rate_limit
from schemas import QueryRequest


_RATE_LIMIT_EVENTS: dict[str, deque[float]] = defaultdict(deque)
FINANCE_ROLES = {"Finance Viewer", "Finance Analyst", "Admin"}
_TRIAL_WARNING_COUNT = 30
_TRIAL_BLOCK_COUNT = 50
_TRIAL_CARD_BLOCK_DAY = 11
_PILOT_BYPASS_DISCOUNT = "PILOT6MO"


def _db_path() -> str:
    """Resolve current DB_PATH at call time.

    Tests patch `main.DB_PATH` directly (without touching `settings.DB_PATH`),
    so we re-read it on every call rather than capturing at import time.
    """
    try:
        import main as _main  # local import: avoid circular at module load
        return _main.DB_PATH
    except Exception:
        return settings.DB_PATH


def _ops_store() -> OperationalStore:
    return OperationalStore(_db_path())


def _connect_app_db() -> sqlite3.Connection:
    conn = sqlite3.connect(_db_path())
    conn.row_factory = sqlite3.Row
    return conn


def _ensure_pilot_tables() -> None:
    _ops_store().ensure_tables()
    if str(settings.LEARNING_STORE or "").strip().lower() != "postgres":
        conn = _connect_app_db()
        try:
            ensure_learning_tables(conn)
            conn.commit()
        finally:
            conn.close()


def _ensure_feedback_tables() -> None:
    _ensure_pilot_tables()


def _get_pilot_user(request: Request) -> dict[str, str]:
    principal = getattr(request.state, "auth_principal", None)
    if isinstance(principal, AuthPrincipal):
        role = str(principal.role or settings.DEFAULT_USER_ROLE).strip() or settings.DEFAULT_USER_ROLE
        if role not in FINANCE_ROLES and role.lower() not in {"admin", "analyst", "viewer"}:
            raise HTTPException(status_code=403, detail="Invalid pilot role")
        return {
            "user_id": principal.user_id,
            "role": role,
            "department": principal.department,
            "org_id": principal.org_id,
        }
    raw_user = get_header_value(request, settings.AUTH_USER_HEADER)
    if settings.AUTH_ENABLED and not str(raw_user or "").strip():
        raise HTTPException(status_code=401, detail="Missing pilot user header")
    user_id = str(raw_user or settings.DEFAULT_USER_ID).strip()
    role = str(get_header_value(request, settings.AUTH_ROLE_HEADER, settings.DEFAULT_USER_ROLE) or settings.DEFAULT_USER_ROLE).strip()
    if role not in FINANCE_ROLES:
        raise HTTPException(status_code=403, detail="Invalid pilot role")
    department = str(get_header_value(request, settings.AUTH_DEPARTMENT_HEADER, "") or "").strip()
    org_id = str(get_header_value(request, settings.AUTH_ORG_HEADER, "default") or "default").strip() or "default"
    return {"user_id": user_id or "anonymous", "role": role, "department": department, "org_id": org_id}


def _verify_api_key(request: Request) -> None:
    expected = str(settings.APP_API_KEY or "").strip()
    if not expected:
        return
    header_name = str(settings.APP_API_KEY_HEADER or "X-App-Key").strip() or "X-App-Key"
    provided = str(get_header_value(request, header_name, "") or "").strip()
    if provided != expected:
        raise HTTPException(status_code=401, detail="Invalid or missing pilot API key")


def _verify_internal_secret(request: Request) -> None:
    expected = str(settings.INTERNAL_CRON_SECRET or "").strip()
    provided = str(request.headers.get("X-Cron-Secret") or "").strip()
    if not expected or not hmac.compare_digest(provided, expected):
        raise HTTPException(status_code=403, detail="Invalid cron secret")


def _normalized_role(value: Any) -> str:
    return str(value or "").strip().lower()


def _has_admin_role(value: Any) -> bool:
    return _normalized_role(value) in {"admin", "owner"}


def _has_admin_or_analyst_role(value: Any) -> bool:
    return _normalized_role(value) in {"admin", "owner", "analyst"}


def _get_user_policy_sync(user_id: str, role: str) -> dict[str, list[str]]:
    return _ops_store().get_user_policy(user_id, role)


async def _build_access_context(request: Request) -> dict[str, Any]:
    # JWT principal already resolved by middleware — use it directly, skip
    # legacy header/API-key auth so Supabase-authenticated users can query.
    principal: AuthPrincipal | None = getattr(request.state, "auth_principal", None)
    if principal is not None:
        normalized_role = _normalized_role(principal.role)
        policy = await asyncio.to_thread(_get_user_policy_sync, principal.user_id, principal.role)
        return {
            "user_id": principal.user_id,
            "email": principal.email,
            "role": principal.role,
            "department": principal.department,
            "org_id": principal.org_id,
            # Trial users query the shared read-only demo dataset (public sample
            # data), so row-level RBAC must not apply — otherwise their empty
            # policy injects `WHERE 1 = 0` and every query returns no rows.
            "rbac_enabled": bool(
                settings.RBAC_ENABLED
                and normalized_role not in {"admin", "owner", "trial"}
            ),
            "policy": policy,
        }
    # Fallback: legacy header / API-key auth (pilot/demo mode without Supabase)
    _verify_api_key(request)
    user = _get_pilot_user(request)
    normalized_role = _normalized_role(user["role"])
    policy = await asyncio.to_thread(_get_user_policy_sync, user["user_id"], user["role"])
    return {
        "user_id": user["user_id"],
        "email": user["user_id"] if "@" in str(user["user_id"]) else "",
        "role": user["role"],
        "department": user.get("department", ""),
        "org_id": user.get("org_id", "default"),
        "rbac_enabled": bool(settings.RBAC_ENABLED and normalized_role not in {"admin", "owner", "trial"}),
        "policy": policy,
    }


async def _require_authenticated_access(request: Request) -> dict[str, Any]:
    principal: AuthPrincipal | None = getattr(request.state, "auth_principal", None)
    if principal is None:
        explicit_user = str(get_header_value(request, settings.AUTH_USER_HEADER, "") or "").strip()
        if not explicit_user:
            raise HTTPException(status_code=401, detail="Authentication required")
    return await _build_access_context(request)


async def _require_admin_role(request: Request) -> dict[str, Any]:
    access_context = await _build_access_context(request)
    role = _normalized_role(access_context.get("role"))
    if role == "trial":
        raise HTTPException(status_code=402, detail="Activation required")
    if not _has_admin_role(access_context.get("role")):
        raise HTTPException(status_code=403, detail="Admin role required")
    return access_context


async def _require_admin_or_analyst_role(request: Request) -> dict[str, Any]:
    access_context = await _build_access_context(request)
    role = _normalized_role(access_context.get("role"))
    if role == "trial":
        raise HTTPException(status_code=402, detail="Activation required")
    if not _has_admin_or_analyst_role(access_context.get("role")):
        raise HTTPException(status_code=403, detail="Admin or analyst role required")
    return access_context


def _extract_forwarded_ip(request: Request) -> str:
    for header_name in ("cf-connecting-ip", "x-forwarded-for", "x-real-ip"):
        raw_value = str(request.headers.get(header_name) or "").strip()
        if not raw_value:
            continue
        if header_name == "x-forwarded-for":
            raw_value = raw_value.split(",")[0].strip()
        if raw_value:
            return raw_value[:128]
    if request.client and request.client.host:
        return str(request.client.host).strip()[:128]
    return "unknown"


def _rate_limit_key(req: QueryRequest, client_host: str | None, *, user_id: str | None = None) -> str:
    if settings.PUBLIC_DEMO_MODE:
        return f"ip:{str(client_host or 'unknown').strip()}"
    # SEC-7.2: prefer JWT user_id to prevent session_id rotation bypass
    if user_id:
        return f"user:{user_id}"
    session = str(req.session_id or "").strip()
    if session:
        return f"session:{session}"
    return f"ip:{str(client_host or 'unknown').strip()}"


def _check_bucket_rate_limit(key: str, *, window_seconds: float, max_requests: int, detail: str) -> None:
    if not rate_limit.allow(key, max_requests=max_requests, window_sec=int(window_seconds)):
        raise HTTPException(status_code=429, detail=detail)


def _check_rate_limit(req: QueryRequest, client_host: str | None, *, user_id: str | None = None) -> None:
    if not settings.RATE_LIMIT_ENABLED:
        return

    window = float(settings.RATE_LIMIT_WINDOW_SECONDS)
    max_requests = int(settings.RATE_LIMIT_MAX_REQUESTS)
    key = _rate_limit_key(req, client_host, user_id=user_id)
    _check_bucket_rate_limit(
        f"query:{key}",
        window_seconds=window,
        max_requests=max_requests,
        detail=(
            "Demo đang nhận nhiều yêu cầu. Vui lòng thử lại sau ít phút."
            if settings.PUBLIC_DEMO_MODE
            else (
                f"Rate limit exceeded for {key}. "
                f"Try again in ~{int(window)} seconds."
            )
        ),
    )


def _check_feedback_rate_limit(request: Request) -> None:
    if not settings.FEEDBACK_RATE_LIMIT_ENABLED:
        return

    client_ip = _extract_forwarded_ip(request)
    window = float(settings.FEEDBACK_RATE_LIMIT_WINDOW_SECONDS)
    max_requests = int(settings.FEEDBACK_RATE_LIMIT_MAX_REQUESTS)
    _check_bucket_rate_limit(
        f"feedback:ip:{client_ip}",
        window_seconds=window,
        max_requests=max_requests,
        detail=(
            "Demo đang nhận nhiều yêu cầu. Vui lòng thử lại sau ít phút."
            if settings.PUBLIC_DEMO_MODE
            else (
                f"Feedback rate limit exceeded for ip:{client_ip}. "
                f"Try again in ~{int(window)} seconds."
            )
        ),
    )


def _enforce_public_demo_query_quota(request: Request) -> None:
    if not settings.PUBLIC_DEMO_MODE:
        return
    usage = _ops_store().consume_demo_ip_quota(
        _extract_forwarded_ip(request),
        settings.PUBLIC_DEMO_MAX_REQUESTS_PER_IP,
    )
    if usage.get("allowed"):
        return
    raise HTTPException(
        status_code=429,
        detail="Demo đang nhận nhiều yêu cầu. Vui lòng thử lại sau ít phút.",
    )


def _raise_plan_limit_http(payload: dict[str, Any]) -> None:
    raise HTTPException(
        status_code=403,
        detail={
            "detail": str(payload.get("detail") or "Workspace limit reached"),
            "code": str(payload.get("code") or "plan_limit"),
            "message": str(payload.get("message") or ""),
            "dimension": str(payload.get("dimension") or ""),
            "limit": int(payload.get("limit") or 0),
            "current": int(payload.get("current") or 0),
            "org_id": str(payload.get("org_id") or ""),
            "notes": list(payload.get("notes") or []),
            "options": list(payload.get("options") or []),
        },
    )


def _enforce_workspace_query_limit(
    *,
    req: QueryRequest,
    access_context: dict[str, Any],
    query_id: str,
) -> None:
    from plan_enforcement import query_limit_status
    from routers._audit import _append_audit_log

    payload = query_limit_status(str(access_context.get("org_id") or ""))
    if payload.get("allowed"):
        org_id = str(access_context.get("org_id") or "")
        current = int(payload.get("current") or 0)
        if org_id and org_id != "default" and current > 0:
            import threading
            threading.Thread(
                target=maybe_send_usage_warning,
                args=(org_id, current),
                daemon=True,
            ).start()
        return
    _append_audit_log(
        query_id=query_id,
        access_context=access_context,
        session_id=req.session_id,
        question=req.question,
        sql="",
        tables_used=[],
        row_count=0,
        duration_ms=0,
        status="blocked_plan_limit",
        error=str(payload.get("message") or payload.get("detail") or "Query limit reached"),
    )
    _raise_plan_limit_http(payload)


def _enforce_subscription_active(access_context: dict[str, Any]) -> None:
    """C3.7 — Raise HTTP 402 when org is in read-only billing state."""
    org_id = str(access_context.get("org_id") or "").strip()
    if not org_id or org_id == "default":
        return  # demo/unauthenticated — let through
    try:
        from org_store import get_org as _get_org
        from billing import is_subscription_read_only
        org = _get_org(org_id) or {}
        plan = str(org.get("plan") or "").strip()
        if plan == "pilot_ended":
            raise HTTPException(
                status_code=402,
                detail="Pilot đã kết thúc — Nâng cấp để tiếp tục truy vấn.",
            )
        billing_status = str(org.get("billing_status") or "").strip()
        if billing_status and is_subscription_read_only(billing_status):
            raise HTTPException(
                status_code=402,
                detail="Subscription required — thời gian dùng thử đã hết. Vui lòng thêm phương thức thanh toán.",
            )
    except HTTPException:
        raise
    except Exception:
        pass  # don't block on lookup errors


def _parse_iso_datetime(value: Any) -> datetime | None:
    raw = str(value or "").strip()
    if not raw:
        return None
    try:
        return datetime.fromisoformat(raw.replace("Z", "+00:00"))
    except Exception:
        return None


def _is_pilot_bypass_org(org: dict[str, Any]) -> bool:
    return str(org.get("discount_code") or "").strip().upper() == _PILOT_BYPASS_DISCOUNT


def _trial_gate_snapshot(access_context: dict[str, Any]) -> dict[str, Any]:
    org_id = str(access_context.get("org_id") or "").strip()
    if not org_id or org_id == "default":
        return {"enforced": False}
    try:
        from org_store import get_org as _get_org, get_trial_query_count as _get_trial_query_count

        org = _get_org(org_id) or {}
        if str(org.get("plan") or "").strip() != "trial":
            return {"enforced": False, "org": org, "count": 0}
        if _is_pilot_bypass_org(org):
            return {"enforced": False, "org": org, "count": 0, "bypass": True}

        count = int(_get_trial_query_count(org_id) or 0)
        created_at = _parse_iso_datetime(org.get("created_at"))
        days_since_signup = 0
        if created_at is not None:
            days_since_signup = max(0, (datetime.now(timezone.utc) - created_at.astimezone(timezone.utc)).days)
        has_payment_method = bool(str(org.get("payment_method_added_at") or "").strip())
        # Activation key model: block if trial has expired (14+ days, no activation key)
        activation_key = str(org.get("activation_key") or "").strip()
        trial_expired_no_key = (
            days_since_signup >= 14
            and not activation_key
            and not has_payment_method
        )
        return {
            "enforced": True,
            "org": org,
            "count": count,
            "days_since_signup": days_since_signup,
            "has_payment_method": has_payment_method,
            "should_warn_on_success": count >= (_TRIAL_WARNING_COUNT - 1),
            "should_block_for_limit": count >= (_TRIAL_BLOCK_COUNT - 1),
            "should_block_for_card": days_since_signup >= _TRIAL_CARD_BLOCK_DAY and not has_payment_method,
            "should_block_trial_expired": trial_expired_no_key,
        }
    except Exception:
        return {"enforced": False}


def _enforce_trial_query_access(access_context: dict[str, Any]) -> dict[str, Any]:
    snapshot = _trial_gate_snapshot(access_context)
    if not snapshot.get("enforced"):
        return snapshot
    if snapshot.get("should_block_trial_expired"):
        raise HTTPException(status_code=402, detail="Trial expired. Activate your account to continue.")
    if snapshot.get("should_block_for_limit"):
        raise HTTPException(status_code=402, detail="Trial query limit reached")
    if snapshot.get("should_block_for_card"):
        raise HTTPException(status_code=402, detail="Add payment method to continue")
    return snapshot


async def _require_superadmin(request: Request) -> dict[str, Any]:
    """Gate: authenticated user whose email is in settings.SUPERADMIN_EMAILS."""
    access_context = await _require_authenticated_access(request)
    email = str(access_context.get("email") or "").strip().lower()
    allowed = {e.strip().lower() for e in str(settings.SUPERADMIN_EMAILS or "").split(",") if e.strip()}
    if not allowed or email not in allowed:
        raise HTTPException(status_code=403, detail="Superadmin access required")
    return access_context


def _reject_public_demo_admin_access() -> None:
    if settings.PUBLIC_DEMO_MODE and settings.PUBLIC_DEMO_BLOCK_ADMIN_ENDPOINTS:
        raise HTTPException(status_code=404, detail="Not found")


def _new_query_id() -> str:
    import uuid
    return uuid.uuid4().hex
