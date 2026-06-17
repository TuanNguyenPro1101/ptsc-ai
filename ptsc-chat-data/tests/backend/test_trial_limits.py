import hashlib
import hmac
import json
import sqlite3
import sys
import time
from datetime import datetime, timedelta, timezone
from pathlib import Path

from fastapi.testclient import TestClient

BACKEND_DIR = Path(__file__).resolve().parents[2] / "backend"
if str(BACKEND_DIR) not in sys.path:
    sys.path.insert(0, str(BACKEND_DIR))

import main
import billing_webhooks
import insight
from schemas import RequestIntentDecision


def _stripe_signature(payload: bytes, secret: str, timestamp: int | None = None) -> str:
    ts = int(timestamp or time.time())
    signed = f"{ts}.{payload.decode('utf-8')}".encode("utf-8")
    digest = hmac.new(secret.encode("utf-8"), signed, hashlib.sha256).hexdigest()
    return f"t={ts},v1={digest}"


def _seed_trial_count(db_path: str, org_id: str, count: int) -> None:
    conn = sqlite3.connect(db_path)
    try:
        conn.execute(
            """
            INSERT INTO org_usage_counters (org_id, trial_query_count, updated_at)
            VALUES (?, ?, datetime('now'))
            ON CONFLICT(org_id)
            DO UPDATE SET trial_query_count = excluded.trial_query_count,
                          updated_at = excluded.updated_at
            """,
            (org_id, count),
        )
        conn.commit()
    finally:
        conn.close()


def _update_org(db_path: str, org_id: str, **fields) -> None:
    conn = sqlite3.connect(db_path)
    try:
        assignments = ", ".join(f"{key} = ?" for key in fields)
        params = list(fields.values()) + [org_id]
        conn.execute(f"UPDATE orgs SET {assignments} WHERE org_id = ?", tuple(params))
        conn.commit()
    finally:
        conn.close()


def _get_trial_count(db_path: str, org_id: str) -> int:
    conn = sqlite3.connect(db_path)
    try:
        row = conn.execute(
            "SELECT trial_query_count FROM org_usage_counters WHERE org_id = ?",
            (org_id,),
        ).fetchone()
        return int((row or [0])[0] or 0)
    finally:
        conn.close()


def _make_successful_pipeline():
    async def _fake_pipeline(_question: str, _db_path: str, _followup_context, _access_context):
        return {
            "question": "Top 5 dự án",
            "sql": "SELECT 'PRJ-001' AS project_id, 123 AS revenue",
            "columns": ["project_id", "revenue"],
            "rows": [{"project_id": "PRJ-001", "revenue": 123}],
            "tables_used": ["fact_project_finance"],
            "entity_resolutions": [],
            "cached": False,
            "query_mode": "ranking",
            "planner": {"intent": "project"},
            "rbac_filters_applied": [],
            "decision": {"mode": "auto", "confidence": 0.99, "explanation": "", "options": []},
        }

    async def _fake_insight(_question: str, _sql: str, _rows: list[dict], _tables: list[str]):
        return {
            "summary": "ok",
            "trends": [],
            "anomalies": [],
            "causes": [],
            "actions": [],
            "confidence": 0.9,
            "data_sources": ["fact_project_finance"],
        }

    async def _fake_charts(_question: str, _sql: str, _rows: list[dict], _columns: list[str], _tables: list[str]):
        return []

    def _fake_intent(_question: str):
        return RequestIntentDecision(
            request_intent="analytics_query",
            confidence=1.0,
            reason="test",
            blocked=False,
            suggested_questions=[],
        )

    return _fake_pipeline, _fake_insight, _fake_charts, _fake_intent


def test_trial_query_30_returns_warning_header_and_increments_counter(tmp_path) -> None:
    original_db_path = main.DB_PATH
    original_settings_db_path = main.settings.DB_PATH
    original_api_key = main.settings.OPENAI_API_KEY
    original_ptsc_key = main.settings.APP_API_KEY
    original_connector = main.settings.DATA_CONNECTOR
    original_ops_store = main.settings.OPERATIONS_STORE
    original_pipeline = main._run_pipeline_with_access
    original_insight = insight.generate_insight_payload
    original_charts = insight.generate_chart_configs
    original_intent = main.classify_request_intent

    main.DB_PATH = str(tmp_path / "trial_warn.db")
    main.settings.DB_PATH = main.DB_PATH
    main.settings.OPENAI_API_KEY = "sk-test-key"
    main.settings.APP_API_KEY = "local-secret"
    main.settings.DATA_CONNECTOR = "sqlite"
    main.settings.OPERATIONS_STORE = "sqlite"

    fake_pipeline, fake_insight, fake_charts, fake_intent = _make_successful_pipeline()
    main._run_pipeline_with_access = fake_pipeline
    insight.generate_insight_payload = fake_insight
    insight.generate_chart_configs = fake_charts
    main.classify_request_intent = fake_intent

    try:
        with TestClient(main.app) as client:
            create_res = client.post(
                "/api/auth/post-signup",
                headers={"X-App-Key": "local-secret"},
                json={
                    "user_id": "trial@example.com",
                    "email": "trial@example.com",
                    "org_name": "Trial Org",
                    "org_id": "trial-org",
                    "industry": "heavy_industry",
                    "role": "admin",
                    "plan": "trial",
                },
            )
            assert create_res.status_code == 200

            _seed_trial_count(main.DB_PATH, "trial-org", 29)

            query_res = client.post(
                "/api/query",
                headers={"X-App-Key": "local-secret", "X-PTSC-Org-Id": "trial-org"},
                json={"question": "Top 5 dự án", "session_id": "sess_trial_warn"},
            )
            assert query_res.status_code == 200
            assert query_res.headers.get("X-Trial-Warning") == "30"
            assert _get_trial_count(main.DB_PATH, "trial-org") == 30
    finally:
        main.DB_PATH = original_db_path
        main.settings.DB_PATH = original_settings_db_path
        main.settings.OPENAI_API_KEY = original_api_key
        main.settings.APP_API_KEY = original_ptsc_key
        main.settings.DATA_CONNECTOR = original_connector
        main.settings.OPERATIONS_STORE = original_ops_store
        main._run_pipeline_with_access = original_pipeline
        insight.generate_insight_payload = original_insight
        insight.generate_chart_configs = original_charts
        main.classify_request_intent = original_intent


def test_trial_query_49_still_succeeds_but_50th_attempt_blocks(tmp_path) -> None:
    original_db_path = main.DB_PATH
    original_settings_db_path = main.settings.DB_PATH
    original_api_key = main.settings.OPENAI_API_KEY
    original_ptsc_key = main.settings.APP_API_KEY
    original_connector = main.settings.DATA_CONNECTOR
    original_ops_store = main.settings.OPERATIONS_STORE
    original_pipeline = main._run_pipeline_with_access
    original_insight = insight.generate_insight_payload
    original_charts = insight.generate_chart_configs
    original_intent = main.classify_request_intent

    main.DB_PATH = str(tmp_path / "trial_limit.db")
    main.settings.DB_PATH = main.DB_PATH
    main.settings.OPENAI_API_KEY = "sk-test-key"
    main.settings.APP_API_KEY = "local-secret"
    main.settings.DATA_CONNECTOR = "sqlite"
    main.settings.OPERATIONS_STORE = "sqlite"

    fake_pipeline, fake_insight, fake_charts, fake_intent = _make_successful_pipeline()
    main._run_pipeline_with_access = fake_pipeline
    insight.generate_insight_payload = fake_insight
    insight.generate_chart_configs = fake_charts
    main.classify_request_intent = fake_intent

    try:
        with TestClient(main.app) as client:
            create_res = client.post(
                "/api/auth/post-signup",
                headers={"X-App-Key": "local-secret"},
                json={
                    "user_id": "trial@example.com",
                    "email": "trial@example.com",
                    "org_name": "Trial Org",
                    "org_id": "trial-org",
                    "industry": "heavy_industry",
                    "role": "admin",
                    "plan": "trial",
                },
            )
            assert create_res.status_code == 200

            _seed_trial_count(main.DB_PATH, "trial-org", 48)
            q49 = client.post(
                "/api/query",
                headers={"X-App-Key": "local-secret", "X-PTSC-Org-Id": "trial-org"},
                json={"question": "Top 5 dự án", "session_id": "sess_trial_49"},
            )
            assert q49.status_code == 200
            assert _get_trial_count(main.DB_PATH, "trial-org") == 49

            q50 = client.post(
                "/api/query",
                headers={"X-App-Key": "local-secret", "X-PTSC-Org-Id": "trial-org"},
                json={"question": "Top 5 dự án", "session_id": "sess_trial_50"},
            )
            assert q50.status_code == 402
            assert q50.json()["detail"] == "Trial query limit reached"
            assert _get_trial_count(main.DB_PATH, "trial-org") == 49
    finally:
        main.DB_PATH = original_db_path
        main.settings.DB_PATH = original_settings_db_path
        main.settings.OPENAI_API_KEY = original_api_key
        main.settings.APP_API_KEY = original_ptsc_key
        main.settings.DATA_CONNECTOR = original_connector
        main.settings.OPERATIONS_STORE = original_ops_store
        main._run_pipeline_with_access = original_pipeline
        insight.generate_insight_payload = original_insight
        insight.generate_chart_configs = original_charts
        main.classify_request_intent = original_intent


def test_trial_day_11_without_payment_method_blocks(tmp_path) -> None:
    original_db_path = main.DB_PATH
    original_settings_db_path = main.settings.DB_PATH
    original_api_key = main.settings.OPENAI_API_KEY
    original_ptsc_key = main.settings.APP_API_KEY
    original_connector = main.settings.DATA_CONNECTOR
    original_ops_store = main.settings.OPERATIONS_STORE
    original_pipeline = main._run_pipeline_with_access
    original_insight = insight.generate_insight_payload
    original_charts = insight.generate_chart_configs
    original_intent = main.classify_request_intent

    main.DB_PATH = str(tmp_path / "trial_day11_block.db")
    main.settings.DB_PATH = main.DB_PATH
    main.settings.OPENAI_API_KEY = "sk-test-key"
    main.settings.APP_API_KEY = "local-secret"
    main.settings.DATA_CONNECTOR = "sqlite"
    main.settings.OPERATIONS_STORE = "sqlite"

    fake_pipeline, fake_insight, fake_charts, fake_intent = _make_successful_pipeline()
    main._run_pipeline_with_access = fake_pipeline
    insight.generate_insight_payload = fake_insight
    insight.generate_chart_configs = fake_charts
    main.classify_request_intent = fake_intent

    try:
        with TestClient(main.app) as client:
            create_res = client.post(
                "/api/auth/post-signup",
                headers={"X-App-Key": "local-secret"},
                json={
                    "user_id": "trial@example.com",
                    "email": "trial@example.com",
                    "org_name": "Trial Org",
                    "org_id": "trial-org",
                    "industry": "heavy_industry",
                    "role": "admin",
                    "plan": "trial",
                },
            )
            assert create_res.status_code == 200

            # Use a dynamic date so org stays exactly 12 days old (within card-block zone,
            # below 14-day trial-expired threshold added in Task D)
            _twelve_days_ago = (datetime.now(timezone.utc) - timedelta(days=12)).strftime("%Y-%m-%dT%H:%M:%SZ")
            _update_org(main.DB_PATH, "trial-org", created_at=_twelve_days_ago)
            query_res = client.post(
                "/api/query",
                headers={"X-App-Key": "local-secret", "X-PTSC-Org-Id": "trial-org"},
                json={"question": "Top 5 dự án", "session_id": "sess_trial_day11"},
            )
            assert query_res.status_code == 402
            assert query_res.json()["detail"] == "Add payment method to continue"
    finally:
        main.DB_PATH = original_db_path
        main.settings.DB_PATH = original_settings_db_path
        main.settings.OPENAI_API_KEY = original_api_key
        main.settings.APP_API_KEY = original_ptsc_key
        main.settings.DATA_CONNECTOR = original_connector
        main.settings.OPERATIONS_STORE = original_ops_store
        main._run_pipeline_with_access = original_pipeline
        insight.generate_insight_payload = original_insight
        insight.generate_chart_configs = original_charts
        main.classify_request_intent = original_intent


def test_trial_day_11_with_payment_method_allows_query(tmp_path) -> None:
    original_db_path = main.DB_PATH
    original_settings_db_path = main.settings.DB_PATH
    original_api_key = main.settings.OPENAI_API_KEY
    original_ptsc_key = main.settings.APP_API_KEY
    original_connector = main.settings.DATA_CONNECTOR
    original_ops_store = main.settings.OPERATIONS_STORE
    original_pipeline = main._run_pipeline_with_access
    original_insight = insight.generate_insight_payload
    original_charts = insight.generate_chart_configs
    original_intent = main.classify_request_intent

    main.DB_PATH = str(tmp_path / "trial_day11_allow.db")
    main.settings.DB_PATH = main.DB_PATH
    main.settings.OPENAI_API_KEY = "sk-test-key"
    main.settings.APP_API_KEY = "local-secret"
    main.settings.DATA_CONNECTOR = "sqlite"
    main.settings.OPERATIONS_STORE = "sqlite"

    fake_pipeline, fake_insight, fake_charts, fake_intent = _make_successful_pipeline()
    main._run_pipeline_with_access = fake_pipeline
    insight.generate_insight_payload = fake_insight
    insight.generate_chart_configs = fake_charts
    main.classify_request_intent = fake_intent

    try:
        with TestClient(main.app) as client:
            create_res = client.post(
                "/api/auth/post-signup",
                headers={"X-App-Key": "local-secret"},
                json={
                    "user_id": "trial@example.com",
                    "email": "trial@example.com",
                    "org_name": "Trial Org",
                    "org_id": "trial-org",
                    "industry": "heavy_industry",
                    "role": "admin",
                    "plan": "trial",
                },
            )
            assert create_res.status_code == 200

            _update_org(
                main.DB_PATH,
                "trial-org",
                created_at="2026-05-01T00:00:00Z",
                payment_method_added_at="2026-05-10T00:00:00Z",
            )
            query_res = client.post(
                "/api/query",
                headers={"X-App-Key": "local-secret", "X-PTSC-Org-Id": "trial-org"},
                json={"question": "Top 5 dự án", "session_id": "sess_trial_day11_ok"},
            )
            assert query_res.status_code == 200
    finally:
        main.DB_PATH = original_db_path
        main.settings.DB_PATH = original_settings_db_path
        main.settings.OPENAI_API_KEY = original_api_key
        main.settings.APP_API_KEY = original_ptsc_key
        main.settings.DATA_CONNECTOR = original_connector
        main.settings.OPERATIONS_STORE = original_ops_store
        main._run_pipeline_with_access = original_pipeline
        insight.generate_insight_payload = original_insight
        insight.generate_chart_configs = original_charts
        main.classify_request_intent = original_intent


def test_pilot_discount_bypasses_trial_limit_and_card_gate(tmp_path) -> None:
    original_db_path = main.DB_PATH
    original_settings_db_path = main.settings.DB_PATH
    original_api_key = main.settings.OPENAI_API_KEY
    original_ptsc_key = main.settings.APP_API_KEY
    original_connector = main.settings.DATA_CONNECTOR
    original_ops_store = main.settings.OPERATIONS_STORE
    original_pipeline = main._run_pipeline_with_access
    original_insight = insight.generate_insight_payload
    original_charts = insight.generate_chart_configs
    original_intent = main.classify_request_intent

    main.DB_PATH = str(tmp_path / "pilot_bypass.db")
    main.settings.DB_PATH = main.DB_PATH
    main.settings.OPENAI_API_KEY = "sk-test-key"
    main.settings.APP_API_KEY = "local-secret"
    main.settings.DATA_CONNECTOR = "sqlite"
    main.settings.OPERATIONS_STORE = "sqlite"

    fake_pipeline, fake_insight, fake_charts, fake_intent = _make_successful_pipeline()
    main._run_pipeline_with_access = fake_pipeline
    insight.generate_insight_payload = fake_insight
    insight.generate_chart_configs = fake_charts
    main.classify_request_intent = fake_intent

    try:
        with TestClient(main.app) as client:
            create_res = client.post(
                "/api/auth/post-signup",
                headers={"X-App-Key": "local-secret"},
                json={
                    "user_id": "pilot@example.com",
                    "email": "pilot@example.com",
                    "org_name": "Pilot Trial Org",
                    "org_id": "pilot-trial-org",
                    "industry": "heavy_industry",
                    "role": "admin",
                    "plan": "trial",
                },
            )
            assert create_res.status_code == 200

            _seed_trial_count(main.DB_PATH, "pilot-trial-org", 49)
            _update_org(
                main.DB_PATH,
                "pilot-trial-org",
                created_at="2026-05-01T00:00:00Z",
                discount_code="PILOT6MO",
            )

            query_res = client.post(
                "/api/query",
                headers={"X-App-Key": "local-secret", "X-PTSC-Org-Id": "pilot-trial-org"},
                json={"question": "Top 5 dự án", "session_id": "sess_pilot_bypass"},
            )
            assert query_res.status_code == 200
            assert _get_trial_count(main.DB_PATH, "pilot-trial-org") == 49
    finally:
        main.DB_PATH = original_db_path
        main.settings.DB_PATH = original_settings_db_path
        main.settings.OPENAI_API_KEY = original_api_key
        main.settings.APP_API_KEY = original_ptsc_key
        main.settings.DATA_CONNECTOR = original_connector
        main.settings.OPERATIONS_STORE = original_ops_store
        main._run_pipeline_with_access = original_pipeline
        insight.generate_insight_payload = original_insight
        insight.generate_chart_configs = original_charts
        main.classify_request_intent = original_intent


def test_setup_intent_webhook_sets_payment_method_added_at(tmp_path) -> None:
    original_db_path = main.DB_PATH
    original_settings_db_path = main.settings.DB_PATH
    original_api_key = main.settings.OPENAI_API_KEY
    original_ptsc_key = main.settings.APP_API_KEY
    original_connector = main.settings.DATA_CONNECTOR
    original_ops_store = main.settings.OPERATIONS_STORE
    original_webhook_secret = main.settings.STRIPE_WEBHOOK_SECRET

    main.DB_PATH = str(tmp_path / "setup_intent.db")
    main.settings.DB_PATH = main.DB_PATH
    main.settings.OPENAI_API_KEY = "sk-test-key"
    main.settings.APP_API_KEY = "local-secret"
    main.settings.DATA_CONNECTOR = "sqlite"
    main.settings.OPERATIONS_STORE = "sqlite"
    main.settings.STRIPE_WEBHOOK_SECRET = "whsec_test"
    billing_webhooks._processed_event_ids.clear()

    try:
        with TestClient(main.app) as client:
            create_res = client.post(
                "/api/auth/post-signup",
                headers={"X-App-Key": "local-secret"},
                json={
                    "user_id": "trial@example.com",
                    "email": "trial@example.com",
                    "org_name": "Trial Org",
                    "org_id": "trial-org",
                    "industry": "heavy_industry",
                    "role": "admin",
                    "plan": "trial",
                },
            )
            assert create_res.status_code == 200

            event = {
                "id": "evt_setup_intent_ok",
                "type": "setup_intent.succeeded",
                "data": {
                    "object": {
                        "id": "seti_123",
                        "customer": "cus_seti_123",
                        "metadata": {"org_id": "trial-org"},
                    }
                },
            }
            raw = json.dumps(event).encode("utf-8")
            webhook_res = client.post(
                "/api/billing/webhook",
                data=raw,
                headers={
                    "Content-Type": "application/json",
                    "Stripe-Signature": _stripe_signature(raw, "whsec_test"),
                },
            )
            assert webhook_res.status_code == 200
            assert webhook_res.json()["processed"] is True
            assert webhook_res.json()["applied"]["payment_method_added_at"]
    finally:
        billing_webhooks._processed_event_ids.clear()
        main.DB_PATH = original_db_path
        main.settings.DB_PATH = original_settings_db_path
        main.settings.OPENAI_API_KEY = original_api_key
        main.settings.APP_API_KEY = original_ptsc_key
        main.settings.DATA_CONNECTOR = original_connector
        main.settings.OPERATIONS_STORE = original_ops_store
        main.settings.STRIPE_WEBHOOK_SECRET = original_webhook_secret
