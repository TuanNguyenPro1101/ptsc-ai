"""Tests for plan_enforcement.py — seat limits, query limits, enforcement logic.

Business-critical module: wrong logic here either blocks paying users or allows
unlimited usage without payment. All paths are tested with mocked dependencies.
"""

from __future__ import annotations

import sys
from pathlib import Path
from unittest.mock import patch

import pytest

BACKEND_DIR = Path(__file__).resolve().parents[2] / "backend"
if str(BACKEND_DIR) not in sys.path:
    sys.path.insert(0, str(BACKEND_DIR))

import plan_enforcement


# ── helpers ──────────────────────────────────────────────────────────────────

def _usage(
    *,
    plan: str = "trial",
    monthly_query_limit: int = 100,
    seat_limit: int = 5,
    queries_this_month: int = 0,
    seats_used: int = 0,
    notes: list[str] | None = None,
) -> dict:
    return {
        "plan": plan,
        "limits": {
            "monthly_query_limit": monthly_query_limit,
            "seat_limit": seat_limit,
        },
        "usage": {
            "queries_this_month": queries_this_month,
            "seats_used": seats_used,
        },
        "notes": notes or [],
    }


_ORG_STUB = {"org_id": "test-org", "plan": "trial"}


# ── query_limit_status ────────────────────────────────────────────────────────

def test_query_limit_returns_allowed_when_org_not_provisioned() -> None:
    """Unprovisioned org → pass-through (not enforced, always allowed)."""
    with patch.object(plan_enforcement, "get_org", return_value=None):
        result = plan_enforcement.query_limit_status("org-unknown-xyz")
    assert result["allowed"] is True
    assert result.get("enforced") is False
    assert result.get("reason") == "org_not_provisioned"


def test_query_limit_returns_allowed_when_under_limit() -> None:
    """Provisioned org with 40/100 queries used → allowed."""
    with (
        patch.object(plan_enforcement, "get_org", return_value=_ORG_STUB),
        patch.object(plan_enforcement, "org_usage_summary", return_value=_usage(
            monthly_query_limit=100, queries_this_month=40
        )),
    ):
        result = plan_enforcement.query_limit_status("test-org")
    assert result["allowed"] is True
    assert result["enforced"] is True
    assert result["dimension"] == "queries"
    assert result["limit"] == 100
    assert result["current"] == 40


def test_query_limit_returns_allowed_when_limit_is_zero() -> None:
    """Limit of 0 means unlimited → always allowed."""
    with (
        patch.object(plan_enforcement, "get_org", return_value=_ORG_STUB),
        patch.object(plan_enforcement, "org_usage_summary", return_value=_usage(
            monthly_query_limit=0, queries_this_month=9999
        )),
    ):
        result = plan_enforcement.query_limit_status("test-org")
    assert result["allowed"] is True


def test_query_limit_blocks_when_at_exact_limit() -> None:
    """At exactly the limit (current == limit) → blocked."""
    with (
        patch.object(plan_enforcement, "get_org", return_value=_ORG_STUB),
        patch.object(plan_enforcement, "org_usage_summary", return_value=_usage(
            monthly_query_limit=50, queries_this_month=50
        )),
    ):
        result = plan_enforcement.query_limit_status("test-org")
    assert result["allowed"] is False
    assert result["code"] == "query_limit_reached"
    assert result["limit"] == 50
    assert result["current"] == 50
    assert result["dimension"] == "queries"
    assert "test-org" in result.get("message", "")


def test_query_limit_blocks_when_over_limit() -> None:
    """Over the limit → blocked with correct metadata."""
    with (
        patch.object(plan_enforcement, "get_org", return_value=_ORG_STUB),
        patch.object(plan_enforcement, "org_usage_summary", return_value=_usage(
            monthly_query_limit=50, queries_this_month=51, plan="pro"
        )),
    ):
        result = plan_enforcement.query_limit_status("test-org")
    assert result["allowed"] is False
    assert result["code"] == "query_limit_reached"
    assert "pro" in result.get("message", "").lower()


def test_query_limit_payload_includes_upgrade_options() -> None:
    """Blocked response must include at least one upgrade option."""
    with (
        patch.object(plan_enforcement, "get_org", return_value=_ORG_STUB),
        patch.object(plan_enforcement, "org_usage_summary", return_value=_usage(
            monthly_query_limit=10, queries_this_month=10
        )),
    ):
        result = plan_enforcement.query_limit_status("test-org")
    assert isinstance(result.get("options"), list)
    assert len(result["options"]) >= 1
    option_ids = [opt["id"] for opt in result["options"]]
    assert "upgrade_plan" in option_ids


# ── seat_limit_status ─────────────────────────────────────────────────────────

def test_seat_limit_returns_allowed_when_org_not_provisioned() -> None:
    """Unprovisioned org → pass-through."""
    with patch.object(plan_enforcement, "get_org", return_value=None):
        result = plan_enforcement.seat_limit_status("org-none")
    assert result["allowed"] is True
    assert result.get("enforced") is False


def test_seat_limit_returns_existing_member_update() -> None:
    """Adding a user who is already a member → allowed as update, not a new seat."""
    members = [{"user_id": "alice@example.com"}, {"user_id": "bob@example.com"}]
    with (
        patch.object(plan_enforcement, "get_org", return_value=_ORG_STUB),
        patch.object(plan_enforcement, "list_org_members", return_value=members),
        patch.object(plan_enforcement, "org_usage_summary", return_value=_usage(
            seat_limit=2, seats_used=2
        )),
    ):
        result = plan_enforcement.seat_limit_status("test-org", prospective_user_id="alice@example.com")
    assert result["allowed"] is True
    assert result.get("reason") == "existing_member_update"


def test_seat_limit_returns_allowed_when_under_limit() -> None:
    """1/5 seats used, adding new user → allowed."""
    with (
        patch.object(plan_enforcement, "get_org", return_value=_ORG_STUB),
        patch.object(plan_enforcement, "list_org_members", return_value=[{"user_id": "alice@example.com"}]),
        patch.object(plan_enforcement, "org_usage_summary", return_value=_usage(
            seat_limit=5, seats_used=1
        )),
    ):
        result = plan_enforcement.seat_limit_status("test-org", prospective_user_id="charlie@example.com")
    assert result["allowed"] is True
    assert result["dimension"] == "seats"


def test_seat_limit_blocks_when_at_exact_seat_limit() -> None:
    """Exactly at seat limit → blocked with remove_unused_seat option."""
    members = [{"user_id": f"u{i}@example.com"} for i in range(3)]
    with (
        patch.object(plan_enforcement, "get_org", return_value=_ORG_STUB),
        patch.object(plan_enforcement, "list_org_members", return_value=members),
        patch.object(plan_enforcement, "org_usage_summary", return_value=_usage(
            seat_limit=3, seats_used=3
        )),
    ):
        result = plan_enforcement.seat_limit_status("test-org", prospective_user_id="new@example.com")
    assert result["allowed"] is False
    assert result["code"] == "seat_limit_reached"
    assert result["limit"] == 3
    assert result["dimension"] == "seats"
    option_ids = [opt["id"] for opt in result.get("options", [])]
    assert "remove_unused_seat" in option_ids
    assert "upgrade_plan" in option_ids


def test_seat_limit_allows_zero_limit_as_unlimited() -> None:
    """seat_limit=0 → no cap enforced."""
    with (
        patch.object(plan_enforcement, "get_org", return_value=_ORG_STUB),
        patch.object(plan_enforcement, "list_org_members", return_value=[]),
        patch.object(plan_enforcement, "org_usage_summary", return_value=_usage(
            seat_limit=0, seats_used=0
        )),
    ):
        result = plan_enforcement.seat_limit_status("test-org", prospective_user_id="any@example.com")
    assert result["allowed"] is True


def test_seat_limit_without_prospective_user_id() -> None:
    """Calling with no prospective_user_id → enforces seat count check normally."""
    with (
        patch.object(plan_enforcement, "get_org", return_value=_ORG_STUB),
        patch.object(plan_enforcement, "list_org_members", return_value=[]),
        patch.object(plan_enforcement, "org_usage_summary", return_value=_usage(
            seat_limit=5, seats_used=0
        )),
    ):
        result = plan_enforcement.seat_limit_status("test-org")
    assert result["allowed"] is True


# ── monthly_query_limit_for_org ───────────────────────────────────────────────

def test_monthly_query_limit_returns_int() -> None:
    with patch.object(plan_enforcement, "org_usage_summary", return_value=_usage(
        monthly_query_limit=250
    )):
        result = plan_enforcement.monthly_query_limit_for_org("any-org")
    assert isinstance(result, int)
    assert result == 250


def test_monthly_query_limit_returns_zero_when_missing() -> None:
    with patch.object(plan_enforcement, "org_usage_summary", return_value={}):
        result = plan_enforcement.monthly_query_limit_for_org("any-org")
    assert result == 0


# ── _limit_payload shape ──────────────────────────────────────────────────────

def test_limit_payload_shape() -> None:
    """_limit_payload always produces the standard blocked-response schema."""
    payload = plan_enforcement._limit_payload(
        org_id="my-org",
        code="test_limit",
        title="Test Limit",
        detail="You hit a test limit.",
        limit=100,
        current=100,
        dimension="queries",
        notes=["note1"],
    )
    assert payload["allowed"] is False
    assert payload["code"] == "test_limit"
    assert payload["org_id"] == "my-org"
    assert payload["limit"] == 100
    assert payload["current"] == 100
    assert payload["dimension"] == "queries"
    assert "Test Limit" in (payload.get("detail") or "")
    assert "You hit a test limit." in (payload.get("message") or "")
    assert payload["notes"] == ["note1"]
    assert isinstance(payload["options"], list)


def test_limit_payload_notes_defaults_to_empty_list() -> None:
    payload = plan_enforcement._limit_payload(
        org_id="x", code="c", title="t", detail="d", limit=1, current=1, dimension="d"
    )
    assert payload["notes"] == []


# ── tier-accurate limit resolution (activation model) ─────────────────────────

def test_usage_summary_resolves_limits_by_tier_for_paid_org() -> None:
    """Paid org has plan='active' + tier='growth' → limits must come from the
    Growth catalog row, not the Starter fallback."""
    import usage_metrics

    growth_org = {"org_id": "g1", "plan": "active", "tier": "growth", "billing_status": "active"}
    with patch.object(usage_metrics, "get_org", return_value=growth_org), patch.object(
        usage_metrics, "list_org_members", return_value=[{"user_id": "u1"}]
    ), patch.object(usage_metrics, "_count_documents", return_value=(0, [])), patch.object(
        usage_metrics, "OperationalStore"
    ) as MockOps:
        MockOps.return_value.query_usage_summary.return_value = {
            "queries_this_month": 0,
            "cache_hits_this_month": 0,
        }
        summary = usage_metrics.org_usage_summary("g1")

    assert summary["limits"]["monthly_query_limit"] == 2000
    assert summary["limits"]["seat_limit"] == 10
    assert summary["limits"]["rag_doc_limit"] == 50  # Growth catalog (15/50/200)


# ── rag_doc_limit_status ──────────────────────────────────────────────────────

def test_rag_doc_limit_status_not_provisioned() -> None:
    with patch.object(plan_enforcement, "get_org", return_value=None):
        result = plan_enforcement.rag_doc_limit_status("org-unknown")
    assert result["allowed"] is True
    assert result.get("enforced") is False


def test_rag_doc_limit_status_blocks_at_limit() -> None:
    usage = {"limits": {"rag_doc_limit": 50}, "usage": {"rag_docs_uploaded": 50}, "notes": []}
    with patch.object(plan_enforcement, "get_org", return_value={"org_id": "o", "tier": "growth"}), patch.object(
        plan_enforcement, "org_usage_summary", return_value=usage
    ):
        result = plan_enforcement.rag_doc_limit_status("o")
    assert result["allowed"] is False
    assert result["code"] == "rag_doc_limit_reached"
    assert result["dimension"] == "rag_docs"


def test_rag_doc_limit_status_allows_under_limit() -> None:
    usage = {"limits": {"rag_doc_limit": 50}, "usage": {"rag_docs_uploaded": 10}, "notes": []}
    with patch.object(plan_enforcement, "get_org", return_value={"org_id": "o", "tier": "growth"}), patch.object(
        plan_enforcement, "org_usage_summary", return_value=usage
    ):
        result = plan_enforcement.rag_doc_limit_status("o")
    assert result["allowed"] is True
    assert result["limit"] == 50
