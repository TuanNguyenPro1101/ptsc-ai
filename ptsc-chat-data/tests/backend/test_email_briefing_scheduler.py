from __future__ import annotations

import asyncio
import sys
from pathlib import Path
from unittest.mock import patch

import pytest
from starlette.requests import Request

BACKEND_DIR = Path(__file__).resolve().parents[2] / "backend"
if str(BACKEND_DIR) not in sys.path:
    sys.path.insert(0, str(BACKEND_DIR))

import main
from routers import internal


def _request(secret: str | None = None) -> Request:
    headers: list[tuple[bytes, bytes]] = []
    if secret is not None:
        headers.append((b"x-cron-secret", secret.encode("utf-8")))
    return Request({"type": "http", "headers": headers})


def _run(coro):
    return asyncio.run(coro)


def test_internal_briefing_route_is_mounted() -> None:
    assert any(route.path == "/api/internal/cron/run-briefings" for route in main.app.routes)


def test_briefing_cron_returns_disabled_when_flag_off_with_valid_secret(monkeypatch) -> None:
    monkeypatch.setattr(internal.settings, "EMAIL_BRIEFINGS_ENABLED", False)
    monkeypatch.setattr(internal.settings, "INTERNAL_CRON_SECRET", "top-secret")

    result = _run(internal.run_briefings_cron(_request("top-secret"), dry_run=False))

    assert result["status"] == "disabled"
    assert result["total"] == 0


@pytest.mark.parametrize("enabled_flag,provided_secret", [(False, None), (False, "wrong-secret"), (True, None), (True, "wrong-secret")])
def test_briefing_cron_rejects_missing_or_wrong_secret(monkeypatch, enabled_flag: bool, provided_secret: str | None) -> None:
    monkeypatch.setattr(internal.settings, "EMAIL_BRIEFINGS_ENABLED", enabled_flag)
    monkeypatch.setattr(internal.settings, "INTERNAL_CRON_SECRET", "top-secret")

    with pytest.raises(internal.HTTPException) as exc_info:
        _run(internal.run_briefings_cron(_request(provided_secret), dry_run=False))

    assert exc_info.value.status_code == 403


def test_briefing_cron_dry_run_returns_summary_without_real_send(monkeypatch) -> None:
    monkeypatch.setattr(internal.settings, "EMAIL_BRIEFINGS_ENABLED", True)
    monkeypatch.setattr(internal.settings, "INTERNAL_CRON_SECRET", "top-secret")

    captured_dry_run: list[bool] = []

    def _fake_run_daily_briefings(*, dry_run: bool):
        captured_dry_run.append(dry_run)
        return [
            {"status": "sent"},
            {"status": "skipped"},
            {"status": "failed"},
        ]

    with patch.object(internal, "run_daily_briefings", side_effect=_fake_run_daily_briefings):
        result = _run(internal.run_briefings_cron(_request("top-secret"), dry_run=True))

    assert captured_dry_run == [True]
    assert result == {"status": "ok", "sent": 1, "skipped": 1, "failed": 1, "total": 3}
