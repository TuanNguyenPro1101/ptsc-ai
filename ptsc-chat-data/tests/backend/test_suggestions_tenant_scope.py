"""GET /api/suggestions — authentication and tenant scoping.

The endpoint mines the shared query log for "questions people here ask". The log
is ONE file across every tenant, and the endpoint used to be unauthenticated, so
an anonymous caller could read another workspace's real questions back out of it.
"""
from __future__ import annotations

import json
import sys
from pathlib import Path

import pytest
from fastapi.testclient import TestClient

BACKEND_DIR = Path(__file__).resolve().parents[2] / "backend"
if str(BACKEND_DIR) not in sys.path:
    sys.path.insert(0, str(BACKEND_DIR))

import main

_TENANT_A_QUESTION = "Top 5 khách hàng theo doanh thu của riêng tenant A"
_TENANT_B_QUESTION = "Chi phí dự án nội bộ của riêng tenant B"


@pytest.fixture()
def client_with_log(tmp_path):
    original = (main.DB_PATH, main.settings.DB_PATH, main.settings.OPENAI_API_KEY,
                main.settings.LOG_FILE, main.settings.AUTH_MODE)
    main.DB_PATH = str(tmp_path / "suggestions.db")
    main.settings.DB_PATH = main.DB_PATH
    main.settings.OPENAI_API_KEY = "sk-test-key"
    main.settings.AUTH_MODE = "jwt"

    log_file = tmp_path / "query_log.jsonl"
    log_file.write_text("".join(
        json.dumps(entry, ensure_ascii=False) + "\n" for entry in (
            {"org_id": "tenant_a", "question": _TENANT_A_QUESTION},
            {"org_id": "tenant_a", "question": _TENANT_A_QUESTION},
            {"org_id": "tenant_b", "question": _TENANT_B_QUESTION},
            {"org_id": "tenant_b", "question": _TENANT_B_QUESTION},
            {"org_id": "tenant_b", "question": _TENANT_B_QUESTION},
            # Pre-fix lines carry no tenant and must never be served.
            {"question": "Câu hỏi cũ không rõ thuộc workspace nào"},
        )
    ), encoding="utf-8")
    main.settings.LOG_FILE = str(log_file)

    try:
        with TestClient(main.app) as client:
            yield client
    finally:
        (main.DB_PATH, main.settings.DB_PATH, main.settings.OPENAI_API_KEY,
         main.settings.LOG_FILE, main.settings.AUTH_MODE) = original


def test_unauthenticated_request_is_rejected(client_with_log):
    assert client_with_log.get("/api/suggestions").status_code == 401


def test_one_tenant_never_sees_another_tenants_questions(client_with_log):
    resp = client_with_log.get(
        "/api/suggestions",
        headers={"X-App-User": "a@example.com", "X-App-Role": "Admin", "X-App-Org-Id": "tenant_a"},
    )
    assert resp.status_code == 200
    suggestions = resp.json()["suggestions"]
    joined = " ".join(suggestions)
    assert _TENANT_B_QUESTION not in joined
    assert "không rõ thuộc workspace nào" not in joined
    # Still learns from this workspace's own history.
    assert _TENANT_A_QUESTION in suggestions
