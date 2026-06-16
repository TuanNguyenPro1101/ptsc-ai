"""
W2 — Pilot revenue e2e smoke + gap tests.

TASK W2.1: One sequential test function that walks the full paid path:
  signup(trial) → trial gate → activation key → tier limits → Excel onboarding → RAG

TASK W2.2: Gap tests that were missing:
  - RAG doc limit enforcement (rag_doc_limit_status blocks when count >= limit)
  - Cross-tenant RAG isolation (org-A docs never visible to org-B)

All tests are SQLite-only (default conftest lane).
Document-store functions (ingest_document, list_documents) are mocked because
their implementation is Postgres-only (vector DDL, %s placeholders).

Auth: JWT mode throughout (AUTH_MODE=jwt, HS256) so trial role flows through
JWT claims → hydrate_principal_membership → correct 402 on admin-gated endpoints.
Legacy header auth rejects 'trial' as an invalid pilot role (FINANCE_ROLES check)
and can't reproduce the trial gate; JWT is the correct test path.
"""
from __future__ import annotations

import base64
import hashlib
import hmac
import json
import sqlite3
import sys
import time
from io import BytesIO
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import patch

from fastapi.testclient import TestClient
from openpyxl import Workbook

BACKEND_DIR = Path(__file__).resolve().parents[2] / "backend"
if str(BACKEND_DIR) not in sys.path:
    sys.path.insert(0, str(BACKEND_DIR))

import main
from activation import TIER_SEAT_LIMITS, generate_key, persist_key
from observability import utcnow_iso
from sqlite_migrations import run_migrations


# ─── JWT helpers (mirrors test_trial_to_active_flow.py) ──────────────────────

_JWT_SECRET = "e2e-secret"
_JWT_ISSUER = "https://example.supabase.co/auth/v1"
_JWT_AUDIENCE = "authenticated"


def _b64url(value: dict) -> str:
    raw = json.dumps(value, separators=(",", ":"), ensure_ascii=False).encode("utf-8")
    return base64.urlsafe_b64encode(raw).decode("ascii").rstrip("=")


def _hs256_token(payload: dict) -> str:
    header = {"alg": "HS256", "typ": "JWT"}
    enc_header = _b64url(header)
    enc_payload = _b64url(payload)
    signing_input = f"{enc_header}.{enc_payload}".encode("ascii")
    sig = hmac.new(_JWT_SECRET.encode("utf-8"), signing_input, hashlib.sha256).digest()
    enc_sig = base64.urlsafe_b64encode(sig).decode("ascii").rstrip("=")
    return f"{enc_header}.{enc_payload}.{enc_sig}"


def _jwt_headers(*, email: str, org_id: str = "placeholder", role: str = "trial") -> dict[str, str]:
    """Bearer-token headers for an HS256 JWT."""
    token = _hs256_token({
        "sub": email,
        "email": email,
        "iss": _JWT_ISSUER,
        "aud": _JWT_AUDIENCE,
        "exp": int(time.time()) + 3600,
        "email_verified": True,
        "user_metadata": {"role": role},
        "app_metadata": {"org_id": org_id},
    })
    return {"Authorization": f"Bearer {token}"}


# ─── Settings helpers ─────────────────────────────────────────────────────────

def _patch_settings(tmp_path: Path) -> tuple[dict, str]:
    db_path = str(tmp_path / "e2e_revenue.db")
    originals = {
        "DB_PATH": main.DB_PATH,
        "settings_DB_PATH": main.settings.DB_PATH,
        "OPENAI_API_KEY": main.settings.OPENAI_API_KEY,
        "APP_API_KEY": main.settings.APP_API_KEY,
        "DATA_CONNECTOR": main.settings.DATA_CONNECTOR,
        "TENANT_DATASET_DIR": main.settings.TENANT_DATASET_DIR,
        "OPERATIONS_STORE": main.settings.OPERATIONS_STORE,
        "ENABLE_RAG": main.settings.ENABLE_RAG,
        "AUTH_MODE": main.settings.AUTH_MODE,
        "AUTH_ENABLED": main.settings.AUTH_ENABLED,
        "AUTH_JWT_SECRET": main.settings.AUTH_JWT_SECRET,
        "AUTH_JWT_ISSUER": main.settings.AUTH_JWT_ISSUER,
        "AUTH_JWT_AUDIENCE": main.settings.AUTH_JWT_AUDIENCE,
        "SUPABASE_URL": main.settings.SUPABASE_URL,
    }
    main.DB_PATH = db_path
    main.settings.DB_PATH = db_path
    main.settings.OPENAI_API_KEY = "sk-test-key"
    main.settings.APP_API_KEY = ""          # no API-key check; JWT is the gate
    main.settings.DATA_CONNECTOR = "sqlite"
    main.settings.TENANT_DATASET_DIR = str(tmp_path / "tenant_datasets")
    main.settings.OPERATIONS_STORE = "sqlite"
    main.settings.ENABLE_RAG = False
    main.settings.AUTH_MODE = "jwt"
    main.settings.AUTH_ENABLED = True
    main.settings.AUTH_JWT_SECRET = _JWT_SECRET
    main.settings.AUTH_JWT_ISSUER = _JWT_ISSUER
    main.settings.AUTH_JWT_AUDIENCE = _JWT_AUDIENCE
    main.settings.SUPABASE_URL = ""         # force HS256 path, not JWKS
    return originals, db_path


def _restore_settings(originals: dict) -> None:
    main.DB_PATH = originals["DB_PATH"]
    main.settings.DB_PATH = originals["settings_DB_PATH"]
    main.settings.OPENAI_API_KEY = originals["OPENAI_API_KEY"]
    main.settings.APP_API_KEY = originals["APP_API_KEY"]
    main.settings.DATA_CONNECTOR = originals["DATA_CONNECTOR"]
    main.settings.TENANT_DATASET_DIR = originals["TENANT_DATASET_DIR"]
    main.settings.OPERATIONS_STORE = originals["OPERATIONS_STORE"]
    main.settings.ENABLE_RAG = originals["ENABLE_RAG"]
    main.settings.AUTH_MODE = originals["AUTH_MODE"]
    main.settings.AUTH_ENABLED = originals["AUTH_ENABLED"]
    main.settings.AUTH_JWT_SECRET = originals["AUTH_JWT_SECRET"]
    main.settings.AUTH_JWT_ISSUER = originals["AUTH_JWT_ISSUER"]
    main.settings.AUTH_JWT_AUDIENCE = originals["AUTH_JWT_AUDIENCE"]
    main.settings.SUPABASE_URL = originals["SUPABASE_URL"]


# ─── Excel workbook builder ────────────────────────────────────────────────────

def _heavy_workbook_bytes() -> bytes:
    """Minimal heavy_industry workbook sufficient for import commit.

    _auto_provision_org_for_principal always creates orgs with industry='heavy_industry',
    so the e2e import step must match that template.
    """
    wb = Workbook()
    wb.remove(wb.active)
    sheets = {
        "dim_business_unit": [
            ["business_unit_id", "unit_code", "unit_name", "operation_zone",
             "manager_name", "established_date"],
            ["BU-001", "BU1", "Unit One", "South", "Manager One", "2026-01-01"],
        ],
        "dim_customer": [
            ["customer_id", "customer_name", "customer_type", "industry_segment",
             "country", "risk_tier"],
            ["CUS-001", "Customer One", "Enterprise", "Energy", "VN", "Medium"],
        ],
        "dim_project": [
            ["project_id", "project_name", "business_unit_id", "project_type",
             "start_date", "end_date", "planned_progress"],
            ["PRJ-001", "Project One", "BU-001", "EPC", "2026-01-01", "2026-12-31", 0.5],
        ],
        "dim_contract": [
            ["contract_id", "contract_name", "project_id", "customer_id",
             "contract_type", "contract_value", "signed_date", "status", "contract_currency"],
            ["CTR-001", "Contract One", "PRJ-001", "CUS-001", "EPC", 1000000,
             "2026-01-10", "active", "VND"],
        ],
        "fact_project_finance": [
            ["project_id", "date", "revenue", "cost", "actual_progress"],
            ["PRJ-001", "2026-05-01", 1000, 600, 0.4],
        ],
        "fact_contract_billing": [
            ["contract_id", "billing_date", "billed_value", "invoice_number",
             "billing_currency", "exchange_rate_on_date"],
            ["CTR-001", "2026-05-15", 500, "INV-CTR-001", "VND", 1],
        ],
    }
    for sheet_name, rows in sheets.items():
        ws = wb.create_sheet(title=sheet_name)
        for row in rows:
            ws.append(row)
    buf = BytesIO()
    wb.save(buf)
    return buf.getvalue()


def _mechanical_workbook_bytes() -> bytes:
    """Cold-start fixture: enough mechanical data for import + first query."""
    wb = Workbook()
    wb.remove(wb.active)
    sheets = {
        "dim_machine": [
            [
                "machine_code",
                "machine_name",
                "machine_type",
                "production_line",
                "capacity_per_hour",
                "maintenance_cycle_days",
                "commissioned_date",
            ],
            ["MC-001", "Mazak QT-200", "cnc_lathe", "LINE-A", 120, 30, "2026-01-01"],
        ],
        "dim_product": [
            [
                "sku",
                "product_name",
                "category",
                "unit_cost",
                "unit_price",
                "unit_of_measure",
                "standard_cycle_min",
            ],
            ["SKU-001", "Truc inox 12mm", "finished_good", 82000, 135000, "piece", 4.5],
            ["SKU-002", "Phoi inox", "raw_material", 28000, 0, "piece", 0],
        ],
        "dim_bom": [
            ["sku", "component_sku", "qty_per_unit", "unit_cost"],
            ["SKU-001", "SKU-002", 1.2, 28000],
        ],
        "dim_customer": [
            ["customer_code", "customer_name", "industry", "channel", "region", "credit_limit"],
            ["CUS-001", "Honda Viet Nam", "automotive", "oem", "mien_nam", 5000000000],
        ],
        "fact_production_run": [
            [
                "run_id",
                "machine_code",
                "sku",
                "run_date",
                "shift",
                "planned_qty",
                "actual_qty",
                "defect_qty",
                "defect_reason",
                "downtime_minutes",
                "setup_minutes",
                "run_time_minutes",
            ],
            ["RUN-001", "MC-001", "SKU-001", "2026-05-01", "day", 1200, 1140, 18, "tooling", 35, 20, 480],
        ],
        "fact_downtime": [
            ["downtime_id", "machine_code", "incident_date", "duration_minutes", "reason_code", "reason_desc", "shift"],
            ["DT-001", "MC-001", "2026-05-01", 42, "mechanical", "Gay dao cat", "day"],
        ],
        "fact_inventory_on_hand": [
            ["sku", "snapshot_date", "qty_on_hand", "qty_wip", "qty_reserved", "unit_cost"],
            ["SKU-001", "2026-05-01", 680, 95, 210, 82000],
        ],
        "fact_sales_order": [
            [
                "order_id",
                "sku",
                "customer_code",
                "order_date",
                "promised_date",
                "actual_ship_date",
                "qty",
                "unit_price",
                "discount_pct",
                "revenue",
                "cogs",
                "channel",
                "status",
            ],
            ["SO-001", "SKU-001", "CUS-001", "2026-05-01", "2026-05-08", "2026-05-07", 400, 135000, 0.03, 52380000, 32800000, "oem", "shipped"],
        ],
        "fact_invoice": [
            ["invoice_id", "order_id", "customer_code", "invoice_date", "due_date", "gross_amount", "vat_amount", "net_amount", "paid_amount", "status"],
            ["INV-001", "SO-001", "CUS-001", "2026-05-02", "2026-05-30", 52380000, 5238000, 57618000, 30000000, "partial"],
        ],
        "fact_ar_aging": [
            ["customer_code", "invoice_id", "snapshot_date", "days_outstanding", "outstanding_amount", "bucket"],
            ["CUS-001", "INV-001", "2026-05-31", 29, 27618000, "1-30"],
        ],
    }
    for sheet_name, rows in sheets.items():
        ws = wb.create_sheet(title=sheet_name)
        for row in rows:
            ws.append(row)
    buf = BytesIO()
    wb.save(buf)
    return buf.getvalue()


# ─── RAG mock helpers ──────────────────────────────────────────────────────────

_FAKE_INGEST = SimpleNamespace(
    doc_id="doc_e2e_001",
    title="Hợp đồng dịch vụ",
    doc_type="policy",
    chunks=3,
)


def _scoped_doc_list(tenant_id=None) -> list[dict]:
    """Mock list_documents: returns 1 doc for the main e2e org, 0 for others."""
    # match prefix since the real org_id is auto-provisioned (org_XXXXXXXX)
    # — set by the test after discovering the actual org_id
    return getattr(_scoped_doc_list, "_override", {}).get(str(tenant_id or ""), [])


# ─── W2.1: E2E smoke test ─────────────────────────────────────────────────────

def test_pilot_revenue_e2e(tmp_path: Path) -> None:
    """
    End-to-end smoke: signup(trial) → activation → tier limits →
    Excel onboarding → RAG upload + cross-tenant isolation.

    Each assert is labelled "mối nối N" — the handoff between subsystems
    where integration bugs hide. Run in isolation: if step K fails,
    all subsequent steps are irrelevant.
    """
    originals, db_path = _patch_settings(tmp_path)

    with (
        patch("document_store.list_documents", side_effect=lambda tenant_id=None: []) as mock_list,
        patch("document_store.ingest_document", return_value=_FAKE_INGEST) as mock_ingest,
    ):
        try:
            with TestClient(main.app, raise_server_exceptions=False) as client:

                # ── mối nối 1: signup/trial provision ─────────────────────────
                # JWT triggers _auto_provision_org_for_principal → org created with role=trial
                signup_res = client.post(
                    "/api/auth/post-signup",
                    headers=_jwt_headers(email="pilot@orca.example", role="trial"),
                )
                assert signup_res.status_code == 200, f"mối nối 1 FAIL signup: {signup_res.text}"
                signup_data = signup_res.json()
                assert signup_data["plan"] == "trial", f"mối nối 1: plan={signup_data['plan']}"
                org_id = signup_data["org_id"]
                assert org_id, "mối nối 1: org_id missing from response"

                # Verify trial role persisted in DB (not just in JWT claims)
                conn = sqlite3.connect(db_path)
                try:
                    row = conn.execute(
                        "SELECT role FROM org_members WHERE org_id=? AND user_email=?",
                        (org_id, "pilot@orca.example"),
                    ).fetchone()
                finally:
                    conn.close()
                assert row is not None, f"mối nối 1: org_member row missing for org_id={org_id}"
                assert row[0] == "trial", f"mối nối 1: DB role={row[0]}, expected trial"

                # ── mối nối 2: trial limit gate ────────────────────────────────
                # JWT with role=trial → hydrate_principal_membership → role=trial in context
                # → _require_admin_role → 402 Activation required
                members_res = client.get(
                    "/api/orgs/current/members",
                    headers=_jwt_headers(email="pilot@orca.example", role="trial"),
                )
                assert members_res.status_code == 402, (
                    f"mối nối 2 FAIL: expected 402, got {members_res.status_code}: {members_res.text}"
                )
                assert "Activation required" in members_res.text, (
                    f"mối nối 2: wrong error detail: {members_res.text}"
                )

                # ── mối nối 3: activation ──────────────────────────────────────
                # Issue key without email restriction so any user can redeem
                key = generate_key("growth")
                persist_key(
                    key=key,
                    tier="growth",
                    seat_limit=TIER_SEAT_LIMITS["growth"],
                    issued_to_email=None,  # no restriction
                    issued_by="cto@orca.example",
                    issued_at=utcnow_iso(),
                )
                activate_res = client.post(
                    "/api/orgs/current/activate",
                    headers=_jwt_headers(email="pilot@orca.example", role="trial"),
                    json={"key": key},
                )
                assert activate_res.status_code == 200, (
                    f"mối nối 3 FAIL activation: {activate_res.text}"
                )
                act_data = activate_res.json()
                assert act_data["tier"] == "growth", f"mối nối 3: tier={act_data['tier']}"
                assert act_data["plan"] == "active", f"mối nối 3: plan={act_data['plan']}"
                assert act_data["activated_at"], "mối nối 3: activated_at not set"
                assert act_data["seat_limit"] == TIER_SEAT_LIMITS["growth"], (
                    f"mối nối 3: seat_limit={act_data['seat_limit']}"
                )
                # Post-activation: docs endpoint accessible; sample docs purged
                # (ENABLE_RAG=false → delete_sample_corpus_docs is no-op → list returns [])
                docs_res = client.get(
                    "/api/orgs/current/documents",
                    headers=_jwt_headers(email="pilot@orca.example", role="admin"),
                )
                assert docs_res.status_code == 200, (
                    f"mối nối 3: docs endpoint after activation: {docs_res.text}"
                )
                assert isinstance(docs_res.json(), list), "mối nối 3: docs endpoint returned non-list"
                assert len(docs_res.json()) == 0, "mối nối 3: expected 0 sample docs (ENABLE_RAG=false)"

                # ── mối nối 4: tier limits apply correctly after activation ────
                usage_res = client.get(
                    "/api/orgs/current/usage",
                    headers=_jwt_headers(email="pilot@orca.example", role="admin"),
                )
                assert usage_res.status_code == 200, f"mối nối 4 FAIL usage: {usage_res.text}"
                usage_data = usage_res.json()
                limits = usage_data["limits"]
                assert limits["monthly_query_limit"] == 2000, (
                    f"mối nối 4: growth monthly_query_limit={limits['monthly_query_limit']}"
                )
                assert limits["rag_doc_limit"] == 50, (
                    f"mối nối 4: growth rag_doc_limit={limits['rag_doc_limit']}"
                )
                assert limits["seat_limit"] == TIER_SEAT_LIMITS["growth"], (
                    f"mối nối 4: seat_limit={limits['seat_limit']}"
                )
                # plan_enforcement must show under-limit (0 queries / docs consumed)
                from plan_enforcement import query_limit_status, rag_doc_limit_status
                ql_status = query_limit_status(org_id)
                assert ql_status.get("allowed") is True, (
                    f"mối nối 4: query_limit_status={ql_status}"
                )
                rl_status = rag_doc_limit_status(org_id)
                assert rl_status.get("allowed") is True, (
                    f"mối nối 4: rag_doc_limit_status={rl_status}"
                )

                # ── mối nối 5: excel onboarding ────────────────────────────────
                # _auto_provision_org_for_principal always creates heavy_industry orgs;
                # use the matching workbook.
                import_res = client.post(
                    "/api/orgs/current/data/import",
                    headers=_jwt_headers(email="pilot@orca.example", role="admin"),
                    files={
                        "file": (
                            "heavy.xlsx",
                            _heavy_workbook_bytes(),
                            "application/vnd.openxmlformats-officedocument.spreadsheetml.sheet",
                        )
                    },
                )
                assert import_res.status_code == 200, f"mối nối 5 FAIL import: {import_res.text}"
                import_data = import_res.json()
                assert import_data["activated"] is True, "mối nối 5: import not activated"
                assert import_data["template_slug"] == "heavy_industry", (
                    f"mối nối 5: template={import_data['template_slug']}"
                )
                assert import_data["imported_tables"].get("fact_project_finance", 0) >= 1, (
                    "mối nối 5: fact_project_finance row count missing"
                )
                # Verify rows actually landed in the tenant SQLite mart
                dataset_path = import_data["org"].get("active_sqlite_db_path")
                assert dataset_path, "mối nối 5: active_sqlite_db_path missing"
                conn2 = sqlite3.connect(dataset_path)
                try:
                    fin_count = conn2.execute(
                        "SELECT COUNT(*) FROM fact_project_finance"
                    ).fetchone()[0]
                finally:
                    conn2.close()
                assert fin_count >= 1, f"mối nối 5: fact_project_finance={fin_count}"

                # ── mối nối 6: RAG upload + cross-tenant isolation ─────────────
                # Provision a second org via legacy API key (avoids JWT hydration
                # overriding role to trial; we just need a known org_id for isolation).
                main.settings.AUTH_MODE = "header"
                main.settings.APP_API_KEY = "local-secret"
                sig2 = client.post(
                    "/api/auth/post-signup",
                    headers={"X-App-Key": "local-secret"},
                    json={
                        "user_id": "other@orca.example",
                        "email": "other@orca.example",
                        "org_name": "Other Org",
                        "org_id": "other-org",
                        "industry": "heavy_industry",
                        "role": "admin",
                        "plan": "active",
                    },
                )
                assert sig2.status_code == 200, f"mối nối 6: second org signup failed: {sig2.text}"
                main.settings.AUTH_MODE = "jwt"
                main.settings.APP_API_KEY = ""

                # Upload doc for the primary org (ingest_document mocked → no Postgres)
                upload_res = client.post(
                    "/api/orgs/current/documents",
                    headers=_jwt_headers(email="pilot@orca.example", role="admin"),
                    files=[("file", ("contract.txt", b"Hop dong dich vu ky thuat", "text/plain"))],
                )
                assert upload_res.status_code == 200, f"mối nối 6 FAIL upload: {upload_res.text}"
                up_data = upload_res.json()
                assert up_data["doc_id"] == _FAKE_INGEST.doc_id, "mối nối 6: doc_id mismatch"
                assert up_data["chunks"] == _FAKE_INGEST.chunks, "mối nối 6: chunk count mismatch"
                mock_ingest.assert_called_once()

                # Now update list mock to be tenant-scoped: primary org → 1 doc; other → 0
                def _scoped(tenant_id=None) -> list[dict]:
                    if tenant_id == org_id:
                        return [{"doc_id": "doc_e2e_001", "title": "Hợp đồng dịch vụ",
                                 "doc_type": "policy", "created_at": None, "size": None}]
                    return []

                mock_list.side_effect = _scoped

                # Primary org sees its own doc (JWT admin after activation)
                list_primary = client.get(
                    "/api/orgs/current/documents",
                    headers=_jwt_headers(email="pilot@orca.example", role="admin"),
                )
                assert list_primary.status_code == 200
                assert len(list_primary.json()) == 1, (
                    f"mối nối 6: primary org should see 1 doc, got {len(list_primary.json())}"
                )

                # Cross-tenant isolation: other-org sees 0 docs.
                # Use legacy headers (no JWT hydration) since other-org was provisioned legacy.
                main.settings.AUTH_MODE = "header"
                main.settings.APP_API_KEY = "local-secret"
                list_other = client.get(
                    "/api/orgs/current/documents",
                    headers={
                        "X-App-Key": "local-secret",
                        "X-App-Org-Id": "other-org",
                        "X-App-Role": "Admin",
                        "X-App-User": "other@orca.example",
                    },
                )
                main.settings.AUTH_MODE = "jwt"
                main.settings.APP_API_KEY = ""
                assert list_other.status_code == 200, (
                    f"mối nối 6: other-org list_docs: {list_other.text}"
                )
                assert len(list_other.json()) == 0, (
                    f"mối nối 6 ISOLATION FAIL: other-org sees {len(list_other.json())} doc(s)"
                )

        finally:
            _restore_settings(originals)


def test_mechanical_import_cold_start_query_returns_rows(tmp_path: Path) -> None:
    """Cold-start harness: fresh mechanical import must answer the first SQL query."""
    originals, _db_path = _patch_settings(tmp_path)
    main.settings.AUTH_MODE = "header"
    main.settings.AUTH_ENABLED = False
    main.settings.APP_API_KEY = "local-secret"

    try:
        with TestClient(main.app, raise_server_exceptions=False) as client:
            create_res = client.post(
                "/api/auth/post-signup",
                headers={"X-App-Key": "local-secret"},
                json={
                    "user_id": "pilot@mechanical.example",
                    "email": "pilot@mechanical.example",
                    "org_name": "Mechanical Pilot",
                    "org_id": "mechanical-pilot",
                    "industry": "mechanical_manufacturing",
                    "role": "admin",
                    "plan": "active",
                },
            )
            assert create_res.status_code == 200, create_res.text

            import_res = client.post(
                "/api/orgs/current/data/import",
                headers={"X-App-Key": "local-secret", "X-PTSC-Org-Id": "mechanical-pilot", "X-PTSC-Role": "Admin"},
                files={
                    "file": (
                        "mechanical.xlsx",
                        _mechanical_workbook_bytes(),
                        "application/vnd.openxmlformats-officedocument.spreadsheetml.sheet",
                    )
                },
            )
            assert import_res.status_code == 200, import_res.text
            import_payload = import_res.json()
            assert import_payload["template_slug"] == "mechanical_manufacturing"
            assert import_payload["imported_tables"].get("fact_sales_order", 0) >= 1

            query_res = client.post(
                "/api/query",
                headers={
                    "X-App-Key": "local-secret",
                    "X-PTSC-Org-Id": "mechanical-pilot",
                    "X-PTSC-Role": "Admin",
                    "X-PTSC-User": "pilot@mechanical.example",
                },
                json={
                    "question": "top 5 sản phẩm có doanh thu cao nhất",
                    "session_id": "cold_start_mechanical_query",
                },
            )
            assert query_res.status_code == 200, query_res.text
            payload = query_res.json()
            assert payload.get("sql"), payload
            assert payload.get("rows"), payload
    finally:
        _restore_settings(originals)


# ─── W2.2: Gap tests ──────────────────────────────────────────────────────────

def test_rag_doc_limit_enforcement_blocks_when_at_limit(tmp_path: Path) -> None:
    """
    W2.2 gap: rag_doc_limit_status returns allowed=False when
    rag_docs_uploaded >= rag_doc_limit.

    Tests plan_enforcement → usage_metrics → _sqlite_count_documents
    without touching document_store (Postgres-only).
    """
    originals, db_path = _patch_settings(tmp_path)
    try:
        run_migrations(db_path)

        conn = sqlite3.connect(db_path)
        try:
            # Org on growth tier (rag_doc_limit=50)
            conn.execute(
                """INSERT OR IGNORE INTO orgs
                   (org_id, org_name, industry, plan, tier, billing_status, created_at, updated_at)
                   VALUES (?,?,?,?,?,?,datetime('now'),datetime('now'))""",
                ("gap-org", "Gap Org", "heavy_industry", "active", "growth", "active"),
            )
            # Simplified documents table (usage_metrics only needs COUNT)
            conn.execute("""
                CREATE TABLE IF NOT EXISTS documents (
                    doc_id TEXT PRIMARY KEY,
                    tenant_id TEXT NOT NULL DEFAULT 'default',
                    title TEXT NOT NULL DEFAULT '',
                    source_path TEXT NOT NULL DEFAULT '',
                    doc_type TEXT NOT NULL DEFAULT 'policy',
                    created_at TEXT DEFAULT NULL
                )
            """)
            # Fill to the exact limit (growth = 50)
            for i in range(50):
                conn.execute(
                    "INSERT OR IGNORE INTO documents (doc_id, tenant_id) VALUES (?,?)",
                    (f"doc_{i:03d}", "gap-org"),
                )
            conn.commit()
        finally:
            conn.close()

        from plan_enforcement import rag_doc_limit_status

        # At the limit: must be blocked
        status_at_limit = rag_doc_limit_status("gap-org")
        assert status_at_limit.get("allowed") is False, (
            f"rag_doc_limit_status should block at 50/50: {status_at_limit}"
        )
        assert status_at_limit.get("code") == "rag_doc_limit_reached"
        assert status_at_limit.get("limit") == 50
        assert status_at_limit.get("current") == 50

        # Remove 1 doc → allowed again
        conn = sqlite3.connect(db_path)
        try:
            conn.execute("DELETE FROM documents WHERE doc_id='doc_049'")
            conn.commit()
        finally:
            conn.close()

        status_under = rag_doc_limit_status("gap-org")
        assert status_under.get("allowed") is True, (
            f"rag_doc_limit_status should allow at 49/50: {status_under}"
        )
    finally:
        _restore_settings(originals)


def test_rag_doc_limit_api_blocks_upload_when_limit_exceeded(tmp_path: Path) -> None:
    """
    W2.2 gap: uploading when rag_docs_uploaded >= rag_doc_limit returns 402.

    This exercises the real enforcement chain through the API:
    _enforce_rag_doc_limit → rag_doc_limit_status (SQLite count) → RagDocLimitError → 402.

    Unlike test_upload_document_returns_402_when_rag_limit_reached in
    test_rag_org_documents.py (which mocks the raise), this test seeds the
    database to the limit and lets the real enforcement check fire.
    """
    originals, db_path = _patch_settings(tmp_path)
    try:
        with TestClient(main.app, raise_server_exceptions=False) as client:
            # Provision org via JWT
            signup_res = client.post(
                "/api/auth/post-signup",
                headers=_jwt_headers(email="limit@orca.example", role="trial"),
            )
            assert signup_res.status_code == 200, f"setup FAIL: {signup_res.text}"
            org_id = signup_res.json()["org_id"]

            # Set tier to starter (rag_doc_limit=15) and seed documents table
            conn = sqlite3.connect(db_path)
            try:
                conn.execute("UPDATE orgs SET tier='starter', plan='active' WHERE org_id=?", (org_id,))
                conn.execute("""
                    CREATE TABLE IF NOT EXISTS documents (
                        doc_id TEXT PRIMARY KEY,
                        tenant_id TEXT NOT NULL DEFAULT 'default',
                        title TEXT NOT NULL DEFAULT '',
                        source_path TEXT NOT NULL DEFAULT '',
                        doc_type TEXT NOT NULL DEFAULT 'policy',
                        created_at TEXT DEFAULT NULL
                    )
                """)
                # Fill to the starter limit (15 docs)
                for i in range(15):
                    conn.execute(
                        "INSERT OR IGNORE INTO documents (doc_id, tenant_id) VALUES (?,?)",
                        (f"pre_{i:03d}", org_id),
                    )
                conn.commit()
            finally:
                conn.close()

            # Upload one more — _enforce_rag_doc_limit fires before any Postgres call
            upload_res = client.post(
                "/api/orgs/current/documents",
                headers=_jwt_headers(email="limit@orca.example", role="admin"),
                files=[("file", ("extra.txt", b"extra content", "text/plain"))],
            )
            assert upload_res.status_code == 402, (
                f"Expected 402 at doc limit, got {upload_res.status_code}: {upload_res.text}"
            )
    finally:
        _restore_settings(originals)


def test_rag_cross_tenant_isolation_api(tmp_path: Path) -> None:
    """
    W2.2 gap: list_documents is tenant-scoped — org-A docs never visible to org-B.

    Uses mocked list_documents to verify the API passes the correct org_id
    as tenant_id and never leaks another tenant's documents.
    """
    originals, db_path = _patch_settings(tmp_path)

    def _scoped(tenant_id=None) -> list[dict]:
        docs = {
            "org-alpha": [{"doc_id": "doc_alpha", "title": "Alpha Doc",
                           "doc_type": "policy", "created_at": None, "size": None}],
            "org-beta": [{"doc_id": "doc_beta", "title": "Beta Doc",
                          "doc_type": "policy", "created_at": None, "size": None}],
        }
        return docs.get(str(tenant_id or ""), [])

    with patch("document_store.list_documents", side_effect=_scoped):
        try:
            with TestClient(main.app, raise_server_exceptions=False) as client:
                # Provision two orgs with known org_ids via legacy API key signup
                # (JWT auto-provision generates random org_ids; we need deterministic ones)
                main.settings.APP_API_KEY = "local-secret"
                main.settings.AUTH_MODE = "header"  # legacy for signup only
                for org_id, user in [("org-alpha", "alpha@orca.example"),
                                      ("org-beta", "beta@orca.example")]:
                    client.post(
                        "/api/auth/post-signup",
                        headers={"X-App-Key": "local-secret"},
                        json={
                            "user_id": user, "email": user,
                            "org_name": f"Org {org_id}", "org_id": org_id,
                            "industry": "heavy_industry", "role": "admin", "plan": "active",
                        },
                    )

                # Switch back to JWT mode for the isolation assertions
                main.settings.AUTH_MODE = "jwt"
                main.settings.APP_API_KEY = ""

                # org-alpha only sees its own doc
                res_alpha = client.get(
                    "/api/orgs/current/documents",
                    headers=_jwt_headers(email="alpha@orca.example", org_id="org-alpha", role="admin"),
                )
                assert res_alpha.status_code == 200
                alpha_docs = res_alpha.json()
                assert len(alpha_docs) == 1
                assert alpha_docs[0]["doc_id"] == "doc_alpha", "org-alpha sees wrong doc"

                # org-beta only sees its own doc
                res_beta = client.get(
                    "/api/orgs/current/documents",
                    headers=_jwt_headers(email="beta@orca.example", org_id="org-beta", role="admin"),
                )
                assert res_beta.status_code == 200
                beta_docs = res_beta.json()
                assert len(beta_docs) == 1
                assert beta_docs[0]["doc_id"] == "doc_beta", "org-beta sees wrong doc"

                # Cross-check: no leakage
                assert all(d["doc_id"] != "doc_alpha" for d in beta_docs), (
                    "ISOLATION FAIL: doc_alpha leaked into org-beta"
                )
                assert all(d["doc_id"] != "doc_beta" for d in alpha_docs), (
                    "ISOLATION FAIL: doc_beta leaked into org-alpha"
                )
        finally:
            _restore_settings(originals)
