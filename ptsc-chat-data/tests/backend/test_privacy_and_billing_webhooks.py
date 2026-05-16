import base64
import hashlib
import hmac
import json
import sys
import time
from pathlib import Path

from fastapi.testclient import TestClient

BACKEND_DIR = Path(__file__).resolve().parents[2] / "backend"
if str(BACKEND_DIR) not in sys.path:
    sys.path.insert(0, str(BACKEND_DIR))

import main
from privacy_ops import pii_mask_payload


def _stripe_signature(payload: bytes, secret: str, timestamp: int | None = None) -> str:
    ts = int(timestamp or time.time())
    signed = f"{ts}.{payload.decode('utf-8')}".encode("utf-8")
    digest = hmac.new(secret.encode("utf-8"), signed, hashlib.sha256).hexdigest()
    return f"t={ts},v1={digest}"


def test_privacy_mask_endpoint_masks_vietnamese_pii() -> None:
    payload = pii_mask_payload("Liên hệ anh A qua email a@example.com hoặc số 0901234567")
    assert payload["has_pii"] is True
    assert "[EMAIL]" in payload["masked_text"]
    assert "[PHONE]" in payload["masked_text"]
    assert len(payload["spans"]) >= 2


def test_org_export_and_delete_flow_in_sqlite(tmp_path) -> None:
    original_db_path = main.DB_PATH
    original_settings_db_path = main.settings.DB_PATH
    original_api_key = main.settings.OPENAI_API_KEY
    original_ptsc_key = main.settings.APP_API_KEY
    original_connector = main.settings.DATA_CONNECTOR
    original_ops_store = main.settings.OPERATIONS_STORE

    main.DB_PATH = str(tmp_path / "privacy_export.db")
    main.settings.DB_PATH = main.DB_PATH
    main.settings.OPENAI_API_KEY = "sk-test-key"
    main.settings.APP_API_KEY = "local-secret"
    main.settings.DATA_CONNECTOR = "sqlite"
    main.settings.OPERATIONS_STORE = "sqlite"

    try:
        with TestClient(main.app) as client:
            create_res = client.post(
                "/api/auth/post-signup",
                headers={"X-App-Key": "local-secret"},
                json={
                    "user_id": "owner@example.com",
                    "email": "owner@example.com",
                    "org_name": "Delete Me",
                    "org_id": "delete-me",
                    "industry": "heavy_industry",
                    "role": "admin",
                    "plan": "trial",
                },
            )
            assert create_res.status_code == 200

            query_res = client.post(
                "/api/query",
                headers={"X-App-Key": "local-secret", "X-PTSC-Org-Id": "delete-me"},
                json={"question": "billing chậm theo tháng", "session_id": "sess_delete_me"},
            )
            assert query_res.status_code == 200

            export_res = client.get(
                "/api/orgs/current/export?mask_pii=true",
                headers={"X-App-Key": "local-secret", "X-PTSC-Org-Id": "delete-me", "X-PTSC-Role": "Admin"},
            )
            assert export_res.status_code == 200
            export_payload = export_res.json()
            assert export_payload["org"]["org_id"] == "delete-me"
            assert export_payload["mask_pii"] is True
            assert "audit_log" in export_payload["scoped_tables"]

            delete_res = client.delete(
                "/api/orgs/current",
                headers={"X-App-Key": "local-secret", "X-PTSC-Org-Id": "delete-me", "X-PTSC-Role": "Admin"},
            )
            assert delete_res.status_code == 200
            delete_payload = delete_res.json()
            assert delete_payload["deleted"] is True
            assert delete_payload["deleted_counts"]["orgs"] >= 1

            org_res = client.get(
                "/api/orgs/current",
                headers={"X-App-Key": "local-secret", "X-PTSC-Org-Id": "delete-me"},
            )
            assert org_res.status_code == 404
    finally:
        main.DB_PATH = original_db_path
        main.settings.DB_PATH = original_settings_db_path
        main.settings.OPENAI_API_KEY = original_api_key
        main.settings.APP_API_KEY = original_ptsc_key
        main.settings.DATA_CONNECTOR = original_connector
        main.settings.OPERATIONS_STORE = original_ops_store


def test_billing_webhook_updates_org_billing_state(tmp_path) -> None:
    original_db_path = main.DB_PATH
    original_settings_db_path = main.settings.DB_PATH
    original_api_key = main.settings.OPENAI_API_KEY
    original_ptsc_key = main.settings.APP_API_KEY
    original_connector = main.settings.DATA_CONNECTOR
    original_webhook_secret = main.settings.STRIPE_WEBHOOK_SECRET
    original_price = main.settings.STRIPE_PRICE_GROWTH_USD_MONTHLY

    main.DB_PATH = str(tmp_path / "billing_webhook.db")
    main.settings.DB_PATH = main.DB_PATH
    main.settings.OPENAI_API_KEY = "sk-test-key"
    main.settings.APP_API_KEY = "local-secret"
    main.settings.DATA_CONNECTOR = "sqlite"
    main.settings.STRIPE_WEBHOOK_SECRET = "whsec_test"
    main.settings.STRIPE_PRICE_GROWTH_USD_MONTHLY = "price_growth_monthly"

    try:
        with TestClient(main.app) as client:
            create_res = client.post(
                "/api/auth/post-signup",
                headers={"X-App-Key": "local-secret"},
                json={
                    "user_id": "billing@example.com",
                    "email": "billing@example.com",
                    "org_name": "Billing Org",
                    "org_id": "billing-org",
                    "industry": "heavy_industry",
                    "role": "admin",
                    "plan": "trial",
                },
            )
            assert create_res.status_code == 200

            event = {
                "id": "evt_subscription_updated",
                "type": "customer.subscription.updated",
                "data": {
                    "object": {
                        "id": "sub_123",
                        "customer": "cus_123",
                        "status": "active",
                        "currency": "usd",
                        "metadata": {"org_id": "billing-org"},
                        "items": {
                            "data": [
                                {"price": {"id": "price_growth_monthly"}}
                            ]
                        },
                    }
                },
            }
            raw = json.dumps(event).encode("utf-8")
            signature = _stripe_signature(raw, "whsec_test")
            webhook_res = client.post(
                "/api/billing/webhook",
                data=raw,
                headers={
                    "Content-Type": "application/json",
                    "Stripe-Signature": signature,
                },
            )
            assert webhook_res.status_code == 200
            payload = webhook_res.json()
            assert payload["processed"] is True
            assert payload["org_id"] == "billing-org"
            assert payload["applied"]["plan"] == "growth"
            assert payload["applied"]["billing_status"] == "active"
            assert payload["applied"]["stripe_customer_id"] == "cus_123"

            failed_event = {
                "id": "evt_invoice_failed",
                "type": "invoice.payment_failed",
                "data": {
                    "object": {
                        "id": "in_failed",
                        "customer": "cus_123",
                        "subscription": "sub_123",
                        "currency": "usd",
                    }
                },
            }
            raw = json.dumps(failed_event).encode("utf-8")
            webhook_res = client.post(
                "/api/billing/webhook",
                data=raw,
                headers={
                    "Content-Type": "application/json",
                    "Stripe-Signature": _stripe_signature(raw, "whsec_test"),
                },
            )
            assert webhook_res.status_code == 200
            payload = webhook_res.json()
            assert payload["processed"] is True
            assert payload["applied"]["billing_status"] == "past_due"

            paid_event = {
                "id": "evt_invoice_paid",
                "type": "invoice.paid",
                "data": {
                    "object": {
                        "id": "in_paid",
                        "customer": "cus_123",
                        "subscription": "sub_123",
                        "currency": "usd",
                    }
                },
            }
            raw = json.dumps(paid_event).encode("utf-8")
            webhook_res = client.post(
                "/api/billing/webhook",
                data=raw,
                headers={
                    "Content-Type": "application/json",
                    "Stripe-Signature": _stripe_signature(raw, "whsec_test"),
                },
            )
            assert webhook_res.status_code == 200
            payload = webhook_res.json()
            assert payload["processed"] is True
            assert payload["applied"]["billing_status"] == "active"
    finally:
        main.DB_PATH = original_db_path
        main.settings.DB_PATH = original_settings_db_path
        main.settings.OPENAI_API_KEY = original_api_key
        main.settings.APP_API_KEY = original_ptsc_key
        main.settings.DATA_CONNECTOR = original_connector
        main.settings.STRIPE_WEBHOOK_SECRET = original_webhook_secret
        main.settings.STRIPE_PRICE_GROWTH_USD_MONTHLY = original_price
