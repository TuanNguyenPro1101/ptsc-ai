"""Trial users query the shared read-only demo dataset, so row-level RBAC must
be disabled for them. Regression: with RBAC on + an empty trial policy,
_apply_row_level_filters injects `WHERE 1 = 0` and every trial query returned
no rows ('không trả về bảng SQL')."""
import asyncio
import sys
from pathlib import Path
from types import SimpleNamespace

BACKEND_DIR = Path(__file__).resolve().parents[2] / "backend"
if str(BACKEND_DIR) not in sys.path:
    sys.path.insert(0, str(BACKEND_DIR))

from auth import AuthPrincipal
from config import settings
from routers import _deps


def _request_with(principal: AuthPrincipal) -> SimpleNamespace:
    return SimpleNamespace(state=SimpleNamespace(auth_principal=principal))


def _principal(role: str) -> AuthPrincipal:
    return AuthPrincipal(
        user_id="u@example.com", role=role, department="", org_id="org_x",
        email="u@example.com", source="jwt", claims={},
    )


def test_trial_disables_rbac(monkeypatch) -> None:
    monkeypatch.setattr(settings, "RBAC_ENABLED", True)
    monkeypatch.setattr(_deps, "_get_user_policy_sync", lambda user_id, role: {})

    ctx = asyncio.run(_deps._build_access_context(_request_with(_principal("trial"))))
    assert ctx["rbac_enabled"] is False  # demo data is shared/public for trials


def test_non_trial_keeps_rbac_when_enabled(monkeypatch) -> None:
    monkeypatch.setattr(settings, "RBAC_ENABLED", True)
    monkeypatch.setattr(_deps, "_get_user_policy_sync", lambda user_id, role: {})

    ctx = asyncio.run(_deps._build_access_context(_request_with(_principal("analyst"))))
    assert ctx["rbac_enabled"] is True


def test_lowercase_admin_disables_rbac(monkeypatch) -> None:
    monkeypatch.setattr(settings, "RBAC_ENABLED", True)
    monkeypatch.setattr(_deps, "_get_user_policy_sync", lambda user_id, role: {})

    ctx = asyncio.run(_deps._build_access_context(_request_with(_principal("admin"))))
    assert ctx["rbac_enabled"] is False


def test_rbac_off_globally_means_disabled_for_all(monkeypatch) -> None:
    monkeypatch.setattr(settings, "RBAC_ENABLED", False)
    monkeypatch.setattr(_deps, "_get_user_policy_sync", lambda user_id, role: {})

    ctx = asyncio.run(_deps._build_access_context(_request_with(_principal("analyst"))))
    assert ctx["rbac_enabled"] is False
