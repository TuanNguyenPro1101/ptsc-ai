import sys
from pathlib import Path

from fastapi.testclient import TestClient

BACKEND_DIR = Path(__file__).resolve().parents[2] / "backend"
if str(BACKEND_DIR) not in sys.path:
    sys.path.insert(0, str(BACKEND_DIR))

import main


def test_billing_selection_checkout_and_portal_scaffolds(tmp_path) -> None:
    original_db_path = main.DB_PATH
    original_settings_db_path = main.settings.DB_PATH
    original_api_key = main.settings.OPENAI_API_KEY
    original_ptsc_key = main.settings.APP_API_KEY
    original_connector = main.settings.DATA_CONNECTOR
    original_app_base_url = main.settings.APP_BASE_URL
    original_price = main.settings.STRIPE_PRICE_GROWTH_USD_MONTHLY
    original_secret = main.settings.STRIPE_SECRET_KEY

    main.DB_PATH = str(tmp_path / "billing_flow.db")
    main.settings.DB_PATH = main.DB_PATH
    main.settings.OPENAI_API_KEY = "sk-test-key"
    main.settings.APP_API_KEY = "local-secret"
    main.settings.DATA_CONNECTOR = "sqlite"
    main.settings.APP_BASE_URL = "http://localhost:5173"
    main.settings.STRIPE_PRICE_GROWTH_USD_MONTHLY = "price_growth_monthly"
    main.settings.STRIPE_SECRET_KEY = ""

    try:
        with TestClient(main.app) as client:
            create_res = client.post(
                "/api/auth/post-signup",
                headers={"X-App-Key": "local-secret"},
                json={
                    "user_id": "billing@example.com",
                    "email": "billing@example.com",
                    "org_name": "Billing Flow Org",
                    "org_id": "billing-flow-org",
                    "industry": "heavy_industry",
                    "role": "admin",
                    "plan": "trial",
                },
            )
            assert create_res.status_code == 200

            selection_res = client.post(
                "/api/orgs/current/billing/selection",
                headers={"X-App-Key": "local-secret", "X-PTSC-Org-Id": "billing-flow-org", "X-PTSC-Role": "Admin"},
                json={"plan": "growth", "currency": "USD", "cycle": "monthly", "start_trial": True},
            )
            assert selection_res.status_code == 200
            selection = selection_res.json()
            assert selection["org"]["plan"] == "growth"
            assert selection["org"]["billing_currency"] == "USD"
            assert selection["trial_started"] is True

            checkout_res = client.post(
                "/api/orgs/current/billing/checkout-session",
                headers={"X-App-Key": "local-secret", "X-PTSC-Org-Id": "billing-flow-org", "X-PTSC-Role": "Admin"},
                json={"plan": "growth", "currency": "USD", "cycle": "monthly"},
            )
            assert checkout_res.status_code == 200
            checkout = checkout_res.json()
            assert checkout["mode"] == "config_required"
            assert checkout["selected_price"]["price_id"] == "price_growth_monthly"
            assert "STRIPE_SECRET_KEY" in checkout["missing_config"]
            assert checkout["success_url"].endswith("/dashboard/billing?checkout=success")

            portal_res = client.post(
                "/api/orgs/current/billing/portal-session",
                headers={"X-App-Key": "local-secret", "X-PTSC-Org-Id": "billing-flow-org", "X-PTSC-Role": "Admin"},
                json={},
            )
            assert portal_res.status_code == 200
            portal = portal_res.json()
            assert portal["mode"] == "config_required"
            assert "stripe_customer_id" in portal["missing_config"]
            assert portal["return_url"].endswith("/dashboard/billing")
    finally:
        main.DB_PATH = original_db_path
        main.settings.DB_PATH = original_settings_db_path
        main.settings.OPENAI_API_KEY = original_api_key
        main.settings.APP_API_KEY = original_ptsc_key
        main.settings.DATA_CONNECTOR = original_connector
        main.settings.APP_BASE_URL = original_app_base_url
        main.settings.STRIPE_PRICE_GROWTH_USD_MONTHLY = original_price
        main.settings.STRIPE_SECRET_KEY = original_secret
