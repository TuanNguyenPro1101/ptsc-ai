"""§10 end-to-end: the operating loop on a synthetic Mechanical tenant.

import/seed → dashboard reflects (A) → investigation ranks a driver w/ evidence (D)
→ inject a data defect → C surfaces a DataIssue → dashboard card degrades to partial
(C↔A) → investigation surfaces the defect as an exclusion (C↔D) → re-run is
consistent. Phase-1 acceptance gate tying the foundation + C + A + D together through
the real HTTP surface (also the first HTTP-level test of POST /investigations)."""

from __future__ import annotations

import sqlite3
import sys
from pathlib import Path

from fastapi.testclient import TestClient

BACKEND_DIR = Path(__file__).resolve().parents[2] / "backend"
if str(BACKEND_DIR) not in sys.path:
    sys.path.insert(0, str(BACKEND_DIR))

import main  # noqa: E402
from artifact_store import create_artifact  # noqa: E402
from data_batch_store import create_data_batch, mark_data_batch_committed  # noqa: E402
from org_store import update_org_dataset_state  # noqa: E402


def _create_org(client: TestClient, *, org_id: str) -> None:
    response = client.post(
        "/api/auth/post-signup",
        headers={"X-App-Key": "local-secret"},
        json={
            "user_id": f"owner-{org_id}@example.com",
            "email": f"owner-{org_id}@example.com",
            "org_name": f"Org {org_id}",
            "org_id": org_id,
            "industry": "mechanical_manufacturing",
            "role": "admin",
            "plan": "trial",
        },
    )
    assert response.status_code == 200


def _set_org_plan(db_path: str, org_id: str, plan: str) -> None:
    conn = sqlite3.connect(db_path)
    try:
        conn.execute("UPDATE orgs SET plan = ?, updated_at = datetime('now') WHERE org_id = ?", (plan, org_id))
        conn.commit()
    finally:
        conn.close()


def _seed_mechanical_workspace_db(path: Path) -> str:
    schema = Path(__file__).resolve().parents[2] / "templates" / "mechanical_manufacturing" / "schema.sql"
    conn = sqlite3.connect(path)
    try:
        conn.row_factory = sqlite3.Row
        conn.executescript(schema.read_text())
        conn.execute(
            "INSERT INTO dim_machine (machine_code, machine_name, production_line, capacity_per_hour) VALUES "
            "('M1', 'CNC 1', 'LINE-A', 60), ('M2', 'CNC 2', 'LINE-B', 40)"
        )
        conn.execute(
            "INSERT INTO dim_product (sku, product_name, category, unit_cost, unit_price) VALUES "
            "('SKU-1', 'Gear Housing', 'finished_good', 60, 100), "
            "('SKU-2', 'Valve Body', 'finished_good', 80, 130)"
        )
        conn.execute(
            "INSERT INTO dim_customer (customer_code, customer_name, channel) VALUES "
            "('C1', 'ACME', 'oem'), ('C2', 'BETA', 'direct')"
        )
        product_ids = {
            row["sku"]: row["product_id"]
            for row in conn.execute("SELECT product_id, sku FROM dim_product").fetchall()
        }
        customer_ids = {
            row["customer_code"]: row["customer_id"]
            for row in conn.execute("SELECT customer_id, customer_code FROM dim_customer").fetchall()
        }
        # April (previous) revenue 2040 < May (current) 2570 → a clear rise to investigate.
        conn.executemany(
            """
            INSERT INTO fact_sales_order
            (order_id, product_id, customer_id, order_date, promised_date, actual_ship_date, qty, unit_price, revenue, cogs, channel, status)
            VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
            """,
            [
                ("SO-APR-1", product_ids["SKU-1"], customer_ids["C1"], "2026-04-08", "2026-04-15", "2026-04-14", 10, 100, 1000, 650, "oem", "shipped"),
                ("SO-APR-2", product_ids["SKU-2"], customer_ids["C2"], "2026-04-18", "2026-04-25", "2026-04-27", 8, 130, 1040, 720, "direct", "shipped"),
                ("SO-MAY-1", product_ids["SKU-1"], customer_ids["C1"], "2026-05-06", "2026-05-12", "2026-05-11", 14, 100, 1400, 840, "oem", "shipped"),
                ("SO-MAY-2", product_ids["SKU-2"], customer_ids["C2"], "2026-05-16", "2026-05-24", "2026-05-28", 9, 130, 1170, 780, "direct", "shipped"),
            ],
        )
        conn.commit()
    finally:
        conn.close()
    return str(path)


def _activate_workspace(*, org_id: str, workspace_db: str, batch_id: str) -> None:
    update_org_dataset_state(
        org_id=org_id,
        active_import_batch_id=batch_id,
        active_sqlite_db_path=workspace_db,
        active_import_source_path=f"/tmp/{org_id}.xlsx",
        active_imported_at="2026-06-19T09:00:00Z",
    )
    create_data_batch(
        org_id=org_id,
        template="mechanical_manufacturing",
        mode="append",
        target_tables=["fact_sales_order"],
        batch_id=batch_id,
    )
    mark_data_batch_committed(batch_id, org_id=org_id, row_counts={"fact_sales_order": 4})


def _headers(org_id: str) -> dict[str, str]:
    return {
        "X-App-Key": "local-secret",
        "X-PTSC-Org-Id": org_id,
        "X-PTSC-Role": "admin",
        "X-PTSC-User": f"admin-{org_id}@example.com",
    }


def _seed_sales_revenue_data_issue(org_id: str) -> None:
    create_artifact(
        type="data_health",
        tenant_id=org_id,
        created_by="agent:dq",
        title="Data Health Report — mechanical_manufacturing",
        content_json={
            "checked_at": "2026-06-19T10:00:00Z",
            "data_issues": [
                {
                    "id": "issue_e2e_sales_revenue",
                    "title": "Doanh thu tháng 5 có dòng đơn giá bất thường cần rà soát.",
                    "severity": "high",
                    "scope": {"table": "fact_sales_order", "field": "revenue", "period": None, "entity": None},
                    "impacted": {"count": 1, "pct": 25.0},
                    "sample_values": [],
                    "affected_kpis": ["sales_revenue"],
                    "business_impact": None,
                    "likely_cause": "Đơn giá/khuyến mãi nhập sai trên một số đơn.",
                    "remediation_steps": ["Rà soát đơn giá tháng 5."],
                    "actions": [{"type": "recheck"}],
                    "owner": None,
                    "status": "open",
                    "source_batch_id": "batch-1",
                    "created_at": "2026-06-19T10:00:00Z",
                    "resolved_at": None,
                    "evidence": [],
                }
            ],
            "resolved_issues": [],
        },
        generated_by_capability="orca.data.quality",
        model="deterministic",
        prompt_version="deterministic-v2",
    )


def _card(payload: dict, metric_id: str) -> dict:
    for item in payload.get("cards", []):
        if item.get("metric_id") == metric_id:
            return item
    raise AssertionError(f"card {metric_id} not found")


def _investigate(client: TestClient, org_id: str) -> dict:
    res = client.post(
        "/api/orgs/current/investigations",
        headers=_headers(org_id),
        json={"metric": "sales_revenue", "period": "05/2026"},
    )
    assert res.status_code == 200, res.text
    return res.json()


def test_operating_loop_mechanical_e2e(tmp_path):
    orig = (main.DB_PATH, main.settings.DB_PATH, main.settings.OPENAI_API_KEY,
            main.settings.APP_API_KEY, main.settings.DATA_CONNECTOR, main.settings.ENABLE_RAG)
    main.DB_PATH = str(tmp_path / "control.db")
    main.settings.DB_PATH = main.DB_PATH
    main.settings.OPENAI_API_KEY = "sk-test-key"
    main.settings.APP_API_KEY = "local-secret"
    main.settings.DATA_CONNECTOR = "sqlite"
    main.settings.ENABLE_RAG = False
    org_id = "loop_org"
    try:
        with TestClient(main.app) as client:
            _create_org(client, org_id=org_id)
            _set_org_plan(main.DB_PATH, org_id, "growth")
            workspace_db = _seed_mechanical_workspace_db(tmp_path / "ws.db")
            _activate_workspace(org_id=org_id, workspace_db=workspace_db, batch_id="batch-1")

            # === STAGE 1 — dashboard reflects imported data (A) ===
            dash = client.get("/api/orgs/current/dashboard", headers=_headers(org_id))
            assert dash.status_code == 200, dash.text
            dash_body = dash.json()
            assert dash_body["supported"] is True
            assert dash_body["template"] == "mechanical_manufacturing"
            assert dash_body["freshness_ts"]  # from the committed data_batch
            rev = _card(dash_body, "sales_revenue")
            assert rev["value"] and rev["value"] > 0
            assert rev["comparison_period"] == "So với 2026-04"
            assert rev["state"] == "ok"  # clean data, no issue yet

            # === STAGE 2 — investigation ranks a driver w/ evidence, no LLM numbers (D) ===
            inv = _investigate(client, org_id)
            content = inv["content"]
            assert content["variance"]["current_value"] > content["variance"]["previous_value"]
            assert content["drivers"] and len(content["drivers"]) <= 3
            assert content["evidence_items"]
            assert any(e["evidence_class"] == "observed" for e in content["evidence_items"])
            assert content["degraded"] is False
            assert inv["type"] == "investigation" and inv["id"]
            baseline_members = [d["member"] for d in content["drivers"]]

            # === STAGE 3 — inject a data defect → C surfaces a DataIssue ===
            _seed_sales_revenue_data_issue(org_id)
            issues = client.get("/api/orgs/current/data-issues", headers=_headers(org_id))
            assert issues.status_code == 200
            assert any(
                x["scope"]["table"] == "fact_sales_order"
                for x in issues.json()["issues"]
            )

            # === STAGE 4 — dashboard reflects the issue (C↔A): revenue card → partial ===
            dash2 = client.get("/api/orgs/current/dashboard", headers=_headers(org_id))
            rev2 = _card(dash2.json(), "sales_revenue")
            assert rev2["state"] == "partial"
            assert rev2["value"] and rev2["value"] > 0  # honest: still shows the real number

            # === STAGE 5 — investigation surfaces the defect as an exclusion (C↔D) ===
            inv2 = _investigate(client, org_id)
            content2 = inv2["content"]
            assert any(e["evidence_class"] == "unknown" for e in content2["evidence_items"])
            assert any("rà soát" in u or "dữ liệu" in u for u in content2["unknowns"])
            assert content2["confidence"]["level"] in {"medium", "low"}  # data issue lowers confidence

            # === STAGE 6 — re-run is consistent & degrade-safe (deterministic) ===
            inv3 = _investigate(client, org_id)
            content3 = inv3["content"]
            assert content3["degraded"] is False
            assert [d["member"] for d in content3["drivers"]] == baseline_members
    finally:
        (main.DB_PATH, main.settings.DB_PATH, main.settings.OPENAI_API_KEY,
         main.settings.APP_API_KEY, main.settings.DATA_CONNECTOR, main.settings.ENABLE_RAG) = orig
