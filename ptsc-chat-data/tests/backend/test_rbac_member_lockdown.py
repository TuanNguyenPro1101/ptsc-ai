import base64
import hashlib
import hmac
import json
import sys
import time
from io import BytesIO
from pathlib import Path

import pytest
from fastapi.testclient import TestClient
from openpyxl import Workbook

BACKEND_DIR = Path(__file__).resolve().parents[2] / "backend"
if str(BACKEND_DIR) not in sys.path:
    sys.path.insert(0, str(BACKEND_DIR))

import main
from org_store import add_org_member


def _b64url(value: dict) -> str:
    raw = json.dumps(value, separators=(",", ":"), ensure_ascii=False).encode("utf-8")
    return base64.urlsafe_b64encode(raw).decode("ascii").rstrip("=")


def _hs256_token(secret: str, payload: dict) -> str:
    header = {"alg": "HS256", "typ": "JWT"}
    encoded_header = _b64url(header)
    encoded_payload = _b64url(payload)
    signing_input = f"{encoded_header}.{encoded_payload}".encode("ascii")
    signature = hmac.new(secret.encode("utf-8"), signing_input, hashlib.sha256).digest()
    encoded_signature = base64.urlsafe_b64encode(signature).decode("ascii").rstrip("=")
    return f"{encoded_header}.{encoded_payload}.{encoded_signature}"


def _auth_headers(*, secret: str, org_id: str, email: str, role: str) -> dict[str, str]:
    token = _hs256_token(
        secret,
        {
            "sub": email,
            "email": email,
            "iss": "https://example.supabase.co/auth/v1",
            "aud": "authenticated",
            "exp": int(time.time()) + 3600,
            "user_metadata": {"role": role},
            "app_metadata": {"org_id": org_id},
        },
    )
    return {"Authorization": f"Bearer {token}"}


def _create_org(client: TestClient, *, org_id: str, industry: str, owner_email: str) -> None:
    response = client.post(
        "/api/auth/post-signup",
        headers={"X-App-Key": "local-secret"},
        json={
            "user_id": owner_email,
            "email": owner_email,
            "org_name": f"Org {org_id}",
            "org_id": org_id,
            "industry": industry,
            "role": "admin",
            "plan": "trial",
        },
    )
    assert response.status_code == 200


def _add_viewer_member(*, org_id: str, user_email: str) -> None:
    add_org_member(
        org_id=org_id,
        user_id=user_email,
        user_email=user_email,
        role="viewer",
        invited_by="owner@example.com",
    )


def _commerce_workbook_bytes() -> bytes:
    workbook = Workbook()
    default = workbook.active
    workbook.remove(default)

    sheets = {
        "dim_product": [
            ["sku", "product_name", "category", "brand", "unit_cost", "unit_price", "unit_of_measure"],
            ["SKU-001", "Safety Helmet", "PPE", "ORCA", 10, 15, "piece"],
        ],
        "dim_customer": [
            ["customer_code", "customer_name", "segment", "channel", "region"],
            ["CUS-001", "Alpha Retail", "B2B", "offline", "HCMC"],
        ],
        "dim_warehouse": [
            ["warehouse_code", "warehouse_name", "location", "region", "capacity_sqm"],
            ["WH-01", "Main Warehouse", "Thu Duc", "South", 1000],
        ],
        "fact_sales": [
            ["order_id", "sku", "customer_code", "order_date", "qty", "unit_price", "discount_pct", "channel"],
            ["ORD-001", "SKU-001", "CUS-001", "2026-05-01", 5, 15, 0, "offline"],
        ],
        "fact_inventory": [
            ["sku", "warehouse_code", "snapshot_date", "qty_on_hand", "qty_reserved", "reorder_point"],
            ["SKU-001", "WH-01", "2026-05-01", 100, 5, 20],
        ],
        "fact_shipment": [
            ["shipment_id", "order_id", "ship_date", "promised_date", "actual_date", "status", "delivery_cost", "route_code", "driver_code"],
            ["SHP-001", "ORD-001", "2026-05-01", "2026-05-02", "2026-05-02", "delivered", 2.5, "R-01", "DRV-01"],
        ],
    }

    for sheet_name, rows in sheets.items():
        sheet = workbook.create_sheet(title=sheet_name)
        for row in rows:
            sheet.append(row)

    buffer = BytesIO()
    workbook.save(buffer)
    return buffer.getvalue()


def _preview_csv_bytes() -> bytes:
    return (
        "business_unit_id,unit_code,unit_name,operation_zone,manager_name,established_date\n"
        "BU-001,OPS,Operations South,South,Nguyen Van A,2024-01-01\n"
    ).encode("utf-8")


CASES: dict[str, dict[str, str | int]] = {
    "members_create": {"industry": "heavy_industry", "admin_status": 200},
    "members_invite": {"industry": "heavy_industry", "admin_status": 200},
    "template_apply": {"industry": "heavy_industry", "admin_status": 200},
    "import_preview": {"industry": "heavy_industry", "admin_status": 200},
    "import_commit": {"industry": "commerce_logistics", "admin_status": 200},
    "definitions_update": {"industry": "commerce_logistics", "admin_status": 200},
    "semantic_save": {"industry": "heavy_industry", "admin_status": 410},
    "export": {"industry": "heavy_industry", "admin_status": 200},
    "delete_org": {"industry": "heavy_industry", "admin_status": 200},
    "audit_prune": {"industry": "heavy_industry", "admin_status": 200},
    "billing_selection": {"industry": "heavy_industry", "admin_status": 200},
    "billing_checkout": {"industry": "heavy_industry", "admin_status": 200},
    "billing_portal": {"industry": "heavy_industry", "admin_status": 200},
}


def _perform_case_request(client: TestClient, *, case_name: str, headers: dict[str, str]):
    if case_name == "members_create":
        return client.post(
            "/api/orgs/current/members",
            headers=headers,
            json={"user_id": "new-member@example.com", "user_email": "new-member@example.com", "role": "viewer"},
        )
    if case_name == "members_invite":
        return client.post(
            "/api/orgs/current/members/invite",
            headers=headers,
            json={"email": "new-member@example.com", "role": "viewer"},
        )
    if case_name == "template_apply":
        return client.post(
            "/api/orgs/current/template",
            headers=headers,
            json={"template_slug": "commerce_logistics", "bootstrap_sample_corpus": False},
        )
    if case_name == "import_preview":
        return client.post(
            "/api/orgs/current/data/import-preview",
            headers=headers,
            files={"file": ("dim_business_unit.csv", _preview_csv_bytes(), "text/csv")},
        )
    if case_name == "import_commit":
        return client.post(
            "/api/orgs/current/data/import",
            headers=headers,
            files={
                "file": (
                    "commerce.xlsx",
                    _commerce_workbook_bytes(),
                    "application/vnd.openxmlformats-officedocument.spreadsheetml.sheet",
                )
            },
        )
    if case_name == "definitions_update":
        return client.patch(
            "/api/orgs/current/definitions",
            headers=headers,
            json={
                "metrics": [
                    {
                        "name": "revenue_by_channel",
                        "label": "Doanh thu theo kenh ban hang",
                        "description": "Override theo cach goi noi bo",
                    }
                ],
                "columns": [
                    {
                        "table_name": "fact_sales",
                        "column_name": "channel",
                        "label": "Kenh ban hang",
                        "description": "Kenh doanh thu chinh",
                    }
                ],
            },
        )
    if case_name == "semantic_save":
        return client.put(
            "/api/orgs/current/semantic",
            headers=headers,
            json={
                "template": "heavy_industry",
                "override_yaml": "metrics:\n  revenue:\n    label: Doanh thu\n",
                "updated_by": "owner@example.com",
            },
        )
    if case_name == "export":
        return client.get("/api/orgs/current/export?mask_pii=true", headers=headers)
    if case_name == "delete_org":
        return client.delete("/api/orgs/current", headers=headers)
    if case_name == "audit_prune":
        return client.post("/api/orgs/current/audit/prune?dry_run=true", headers=headers)
    if case_name == "billing_selection":
        return client.post(
            "/api/orgs/current/billing/selection",
            headers=headers,
            json={"plan": "growth", "currency": "USD", "cycle": "monthly", "start_trial": True},
        )
    if case_name == "billing_checkout":
        return client.post(
            "/api/orgs/current/billing/checkout-session",
            headers=headers,
            json={"plan": "growth", "currency": "USD", "cycle": "monthly"},
        )
    if case_name == "billing_portal":
        return client.post(
            "/api/orgs/current/billing/portal-session",
            headers=headers,
            json={},
        )
    raise AssertionError(f"Unhandled case: {case_name}")


@pytest.mark.parametrize("case_name", list(CASES.keys()))
def test_admin_endpoints_allow_admin(case_name: str, tmp_path) -> None:
    original_db_path = main.DB_PATH
    original_settings_db_path = main.settings.DB_PATH
    original_api_key = main.settings.OPENAI_API_KEY
    original_ptsc_key = main.settings.APP_API_KEY
    original_connector = main.settings.DATA_CONNECTOR
    original_auth_mode = main.settings.AUTH_MODE
    original_auth_enabled = main.settings.AUTH_ENABLED
    original_secret = main.settings.AUTH_JWT_SECRET
    original_issuer = main.settings.AUTH_JWT_ISSUER
    original_audience = main.settings.AUTH_JWT_AUDIENCE
    original_supabase_url = main.settings.SUPABASE_URL
    original_app_base_url = main.settings.APP_BASE_URL
    original_price = main.settings.STRIPE_PRICE_GROWTH_USD_MONTHLY
    original_stripe_secret = main.settings.STRIPE_SECRET_KEY
    original_dataset_dir = main.settings.TENANT_DATASET_DIR

    main.DB_PATH = str(tmp_path / f"{case_name}.db")
    main.settings.DB_PATH = main.DB_PATH
    main.settings.OPENAI_API_KEY = "sk-test-key"
    main.settings.APP_API_KEY = "local-secret"
    main.settings.DATA_CONNECTOR = "sqlite"
    main.settings.AUTH_MODE = "hybrid"
    main.settings.AUTH_ENABLED = False
    main.settings.AUTH_JWT_SECRET = "super-secret"
    main.settings.AUTH_JWT_ISSUER = "https://example.supabase.co/auth/v1"
    main.settings.AUTH_JWT_AUDIENCE = "authenticated"
    main.settings.SUPABASE_URL = ""
    main.settings.APP_BASE_URL = "http://localhost:5173"
    main.settings.STRIPE_PRICE_GROWTH_USD_MONTHLY = "price_growth_monthly"
    main.settings.STRIPE_SECRET_KEY = ""
    main.settings.TENANT_DATASET_DIR = str(tmp_path / "tenant_datasets")

    org_id = f"{case_name.replace('_', '-')}-org"
    owner_email = "owner@example.com"
    viewer_email = "viewer@example.com"
    admin_headers = _auth_headers(secret="super-secret", org_id=org_id, email=owner_email, role="admin")

    try:
        with TestClient(main.app) as client:
            _create_org(client, org_id=org_id, industry=CASES[case_name]["industry"], owner_email=owner_email)
            _add_viewer_member(org_id=org_id, user_email=viewer_email)

            response = _perform_case_request(client, case_name=case_name, headers=admin_headers)

        assert response.status_code == int(CASES[case_name]["admin_status"])
    finally:
        main.DB_PATH = original_db_path
        main.settings.DB_PATH = original_settings_db_path
        main.settings.OPENAI_API_KEY = original_api_key
        main.settings.APP_API_KEY = original_ptsc_key
        main.settings.DATA_CONNECTOR = original_connector
        main.settings.AUTH_MODE = original_auth_mode
        main.settings.AUTH_ENABLED = original_auth_enabled
        main.settings.AUTH_JWT_SECRET = original_secret
        main.settings.AUTH_JWT_ISSUER = original_issuer
        main.settings.AUTH_JWT_AUDIENCE = original_audience
        main.settings.SUPABASE_URL = original_supabase_url
        main.settings.APP_BASE_URL = original_app_base_url
        main.settings.STRIPE_PRICE_GROWTH_USD_MONTHLY = original_price
        main.settings.STRIPE_SECRET_KEY = original_stripe_secret
        main.settings.TENANT_DATASET_DIR = original_dataset_dir


@pytest.mark.parametrize("case_name", list(CASES.keys()))
def test_admin_endpoints_block_member(case_name: str, tmp_path) -> None:
    original_db_path = main.DB_PATH
    original_settings_db_path = main.settings.DB_PATH
    original_api_key = main.settings.OPENAI_API_KEY
    original_ptsc_key = main.settings.APP_API_KEY
    original_connector = main.settings.DATA_CONNECTOR
    original_auth_mode = main.settings.AUTH_MODE
    original_auth_enabled = main.settings.AUTH_ENABLED
    original_secret = main.settings.AUTH_JWT_SECRET
    original_issuer = main.settings.AUTH_JWT_ISSUER
    original_audience = main.settings.AUTH_JWT_AUDIENCE
    original_supabase_url = main.settings.SUPABASE_URL
    original_app_base_url = main.settings.APP_BASE_URL
    original_price = main.settings.STRIPE_PRICE_GROWTH_USD_MONTHLY
    original_stripe_secret = main.settings.STRIPE_SECRET_KEY
    original_dataset_dir = main.settings.TENANT_DATASET_DIR

    main.DB_PATH = str(tmp_path / f"member-{case_name}.db")
    main.settings.DB_PATH = main.DB_PATH
    main.settings.OPENAI_API_KEY = "sk-test-key"
    main.settings.APP_API_KEY = "local-secret"
    main.settings.DATA_CONNECTOR = "sqlite"
    main.settings.AUTH_MODE = "hybrid"
    main.settings.AUTH_ENABLED = False
    main.settings.AUTH_JWT_SECRET = "super-secret"
    main.settings.AUTH_JWT_ISSUER = "https://example.supabase.co/auth/v1"
    main.settings.AUTH_JWT_AUDIENCE = "authenticated"
    main.settings.SUPABASE_URL = ""
    main.settings.APP_BASE_URL = "http://localhost:5173"
    main.settings.STRIPE_PRICE_GROWTH_USD_MONTHLY = "price_growth_monthly"
    main.settings.STRIPE_SECRET_KEY = ""
    main.settings.TENANT_DATASET_DIR = str(tmp_path / "tenant_datasets")

    org_id = f"member-{case_name.replace('_', '-')}-org"
    owner_email = "owner@example.com"
    viewer_email = "viewer@example.com"
    member_headers = _auth_headers(secret="super-secret", org_id=org_id, email=viewer_email, role="viewer")

    try:
        with TestClient(main.app) as client:
            _create_org(client, org_id=org_id, industry=CASES[case_name]["industry"], owner_email=owner_email)
            _add_viewer_member(org_id=org_id, user_email=viewer_email)

            response = _perform_case_request(client, case_name=case_name, headers=member_headers)

        assert response.status_code == 403
        assert response.json()["detail"] == "Admin role required"
    finally:
        main.DB_PATH = original_db_path
        main.settings.DB_PATH = original_settings_db_path
        main.settings.OPENAI_API_KEY = original_api_key
        main.settings.APP_API_KEY = original_ptsc_key
        main.settings.DATA_CONNECTOR = original_connector
        main.settings.AUTH_MODE = original_auth_mode
        main.settings.AUTH_ENABLED = original_auth_enabled
        main.settings.AUTH_JWT_SECRET = original_secret
        main.settings.AUTH_JWT_ISSUER = original_issuer
        main.settings.AUTH_JWT_AUDIENCE = original_audience
        main.settings.SUPABASE_URL = original_supabase_url
        main.settings.APP_BASE_URL = original_app_base_url
        main.settings.STRIPE_PRICE_GROWTH_USD_MONTHLY = original_price
        main.settings.STRIPE_SECRET_KEY = original_stripe_secret
        main.settings.TENANT_DATASET_DIR = original_dataset_dir
