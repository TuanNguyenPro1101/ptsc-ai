from __future__ import annotations

import base64
import hashlib
import hmac
import json
import time
from dataclasses import dataclass
from typing import Any

import httpx
from fastapi import HTTPException, Request

from config import settings

# ── JWKS cache for Supabase RS256 verification ──────────────────────────────
_jwks_keys: list[dict[str, Any]] = []
_jwks_fetched_at: float = 0.0
_JWKS_TTL = 3600.0
_HEADER_FALLBACKS = {
    "X-App-Key": "X-PTSC-Key",
    "X-App-User": "X-PTSC-User",
    "X-App-Role": "X-PTSC-Role",
    "X-App-Department": "X-PTSC-Department",
    "X-App-Org-Id": "X-PTSC-Org-Id",
}
_REVERSE_HEADER_FALLBACKS = {value: key for key, value in _HEADER_FALLBACKS.items()}


def get_header_value(request: Request, header_name: str, default: str | None = None) -> str | None:
    configured = str(header_name or "").strip()
    value = request.headers.get(configured) if configured else None
    if value is not None:
        return value

    fallback = _HEADER_FALLBACKS.get(configured) or _REVERSE_HEADER_FALLBACKS.get(configured)
    if fallback:
        value = request.headers.get(fallback)
        if value is not None:
            return value

    return default


def _fetch_jwks(*, force: bool = False) -> list[dict[str, Any]]:
    global _jwks_keys, _jwks_fetched_at
    supabase_url = str(settings.SUPABASE_URL or "").strip().rstrip("/")
    if not supabase_url:
        return []
    now = time.time()
    if not force and _jwks_keys and (now - _jwks_fetched_at) < _JWKS_TTL:
        return _jwks_keys
    try:
        resp = httpx.get(f"{supabase_url}/auth/v1/.well-known/jwks.json", timeout=5)
        resp.raise_for_status()
        _jwks_keys = resp.json().get("keys", [])
        _jwks_fetched_at = now
    except Exception:
        pass
    return _jwks_keys


_SUPPORTED_ASYMMETRIC_ALGS = {"RS256", "RS384", "RS512", "ES256", "ES384", "ES512"}


def _verify_supabase_jwt(token: str) -> dict[str, Any]:
    import jwt as pyjwt
    from jwt.algorithms import ECAlgorithm, RSAAlgorithm

    parts = token.split(".")
    if len(parts) != 3:
        raise HTTPException(status_code=401, detail="Malformed bearer token")
    header = _json_segment(parts[0])
    alg = str(header.get("alg") or "").upper()
    if alg not in _SUPPORTED_ASYMMETRIC_ALGS:
        raise HTTPException(status_code=401, detail=f"Unsupported JWT algorithm: {alg}")
    kid = header.get("kid")

    keys = _fetch_jwks()
    candidates = [k for k in keys if k.get("kid") == kid] if kid else keys
    if not candidates:
        keys = _fetch_jwks(force=True)
        candidates = [k for k in keys if k.get("kid") == kid] if kid else keys
    if not candidates:
        raise HTTPException(status_code=401, detail="JWT signing key not found in JWKS")

    supabase_url = str(settings.SUPABASE_URL or "").strip().rstrip("/")
    issuer = f"{supabase_url}/auth/v1"
    last_exc: Exception | None = None
    for jwk in candidates:
        try:
            jwk_alg = str(jwk.get("alg") or jwk.get("crv") or "").upper()
            if "EC" in jwk_alg or jwk.get("kty") == "EC":
                public_key = ECAlgorithm.from_jwk(jwk)
            else:
                public_key = RSAAlgorithm.from_jwk(jwk)
            payload = pyjwt.decode(
                token,
                public_key,
                algorithms=list(_SUPPORTED_ASYMMETRIC_ALGS),
                audience="authenticated",
                issuer=issuer,
            )
            return payload
        except Exception as exc:
            last_exc = exc
    raise HTTPException(status_code=401, detail=f"JWT verification failed: {last_exc}")


@dataclass(frozen=True)
class AuthPrincipal:
    user_id: str
    role: str
    department: str
    org_id: str
    email: str = ""
    source: str = "anonymous"
    claims: dict[str, Any] | None = None


def hydrate_principal_membership(principal: AuthPrincipal | None) -> AuthPrincipal | None:
    if principal is None or principal.source != "jwt":
        return principal

    from org_store import get_org_membership_by_user

    membership = get_org_membership_by_user(principal.user_id)
    if membership is None and principal.email:
        membership = get_org_membership_by_user(principal.email)
    if not membership:
        return principal

    resolved_role = str(membership.get("role") or principal.role).strip() or principal.role
    resolved_org_id = str(membership.get("org_id") or principal.org_id).strip() or principal.org_id
    return AuthPrincipal(
        user_id=principal.user_id,
        role=resolved_role,
        department=principal.department,
        org_id=resolved_org_id,
        email=principal.email,
        source=principal.source,
        claims=principal.claims,
    )


def _b64url_decode(segment: str) -> bytes:
    padded = segment + "=" * (-len(segment) % 4)
    return base64.urlsafe_b64decode(padded.encode("ascii"))


def _json_segment(segment: str) -> dict[str, Any]:
    raw = _b64url_decode(segment)
    decoded = json.loads(raw.decode("utf-8"))
    if not isinstance(decoded, dict):
        raise HTTPException(status_code=401, detail="Invalid JWT payload")
    return decoded


def _verify_hs256_signature(token: str, secret: str) -> dict[str, Any]:
    parts = token.split(".")
    if len(parts) != 3:
        raise HTTPException(status_code=401, detail="Malformed bearer token")

    header = _json_segment(parts[0])
    payload = _json_segment(parts[1])
    signature = parts[2]

    if str(header.get("alg") or "").upper() != "HS256":
        raise HTTPException(status_code=401, detail="Unsupported JWT algorithm")

    signing_input = f"{parts[0]}.{parts[1]}".encode("ascii")
    expected = hmac.new(secret.encode("utf-8"), signing_input, hashlib.sha256).digest()
    expected_segment = base64.urlsafe_b64encode(expected).decode("ascii").rstrip("=")
    if not hmac.compare_digest(expected_segment, signature):
        raise HTTPException(status_code=401, detail="Invalid bearer token signature")

    return payload


def _validate_registered_claims(claims: dict[str, Any]) -> None:
    now = int(time.time())
    exp = claims.get("exp")
    nbf = claims.get("nbf")
    issuer = str(settings.AUTH_JWT_ISSUER or "").strip()
    audience = str(settings.AUTH_JWT_AUDIENCE or "").strip()

    if exp is not None and int(exp) < now:
        raise HTTPException(status_code=401, detail="Bearer token expired")
    if nbf is not None and int(nbf) > now:
        raise HTTPException(status_code=401, detail="Bearer token not active yet")
    if issuer and str(claims.get("iss") or "").strip() != issuer:
        raise HTTPException(status_code=401, detail="Bearer token issuer mismatch")
    if audience:
        aud_claim = claims.get("aud")
        if isinstance(aud_claim, list):
            allowed = {str(item).strip() for item in aud_claim}
            if audience not in allowed:
                raise HTTPException(status_code=401, detail="Bearer token audience mismatch")
        elif str(aud_claim or "").strip() != audience:
            raise HTTPException(status_code=401, detail="Bearer token audience mismatch")


def principal_from_claims(claims: dict[str, Any]) -> AuthPrincipal:
    user_meta = claims.get("user_metadata") if isinstance(claims.get("user_metadata"), dict) else {}
    app_meta = claims.get("app_metadata") if isinstance(claims.get("app_metadata"), dict) else {}
    email = str(claims.get("email") or "").strip()
    user_id = str(email or claims.get("sub") or settings.DEFAULT_USER_ID).strip() or settings.DEFAULT_USER_ID
    role = str(
        user_meta.get("role")
        or app_meta.get("role")
        or claims.get("role")
        or settings.DEFAULT_USER_ROLE
    ).strip() or settings.DEFAULT_USER_ROLE
    department = str(
        user_meta.get("department")
        or app_meta.get("department")
        or claims.get("department")
        or ""
    ).strip()
    org_id = str(
        app_meta.get("org_id")
        or user_meta.get("org_id")
        or claims.get("org_id")
        or "default"
    ).strip() or "default"
    return AuthPrincipal(
        user_id=user_id,
        role=role,
        department=department,
        org_id=org_id,
        email=email,
        source="jwt",
        claims=claims,
    )


def principal_from_headers(request: Request) -> AuthPrincipal | None:
    user_id = str(get_header_value(request, settings.AUTH_USER_HEADER, "") or "").strip()
    role = str(get_header_value(request, settings.AUTH_ROLE_HEADER, settings.DEFAULT_USER_ROLE) or "").strip()
    department = str(get_header_value(request, settings.AUTH_DEPARTMENT_HEADER, "") or "").strip()
    org_id = str(get_header_value(request, settings.AUTH_ORG_HEADER, "default") or "default").strip() or "default"
    if not user_id:
        return None
    return AuthPrincipal(
        user_id=user_id,
        role=role or settings.DEFAULT_USER_ROLE,
        department=department,
        org_id=org_id,
        source="header",
    )


def principal_from_bearer(request: Request) -> AuthPrincipal | None:
    authorization = str(request.headers.get("Authorization") or "").strip()
    if not authorization.lower().startswith("bearer "):
        return None
    token = authorization.split(" ", 1)[1].strip()
    if not token:
        raise HTTPException(status_code=401, detail="Missing bearer token")

    if str(settings.SUPABASE_URL or "").strip():
        # Supabase asymmetric JWT (ES256/RS256) — JWKS-based, no static secret needed
        claims = _verify_supabase_jwt(token)
    else:
        # Legacy HS256 fallback
        secret = str(settings.AUTH_JWT_SECRET or "").strip()
        if not secret:
            raise HTTPException(status_code=500, detail="AUTH_JWT_SECRET is not configured")
        claims = _verify_hs256_signature(token, secret)
        _validate_registered_claims(claims)

    return principal_from_claims(claims)


def resolve_request_principal(request: Request) -> AuthPrincipal | None:
    auth_mode = str(settings.AUTH_MODE or "header").strip().lower()
    bearer_error: HTTPException | None = None

    if auth_mode in {"jwt", "hybrid"}:
        try:
            principal = principal_from_bearer(request)
            if principal is not None:
                return principal
        except HTTPException as exc:
            bearer_error = exc

    if auth_mode in {"header", "hybrid"} and not settings.PRODUCTION_MODE:
        # Defense-in-depth: config validator already rejects header/hybrid in PRODUCTION_MODE,
        # but this guard ensures the header path is never reached even if settings are misconfigured.
        header_principal = principal_from_headers(request)
        if header_principal is not None:
            return header_principal

    if bearer_error is not None:
        raise bearer_error
    return None
