"""Integration tests for Investigation v1 (Brief D): bounded, evidence-tagged,
degrade-safe, no LLM-invented numbers, Postgres-safe decomposition SQL."""

from __future__ import annotations

import os
import re
import sqlite3
import sys
from pathlib import Path

import pytest

BACKEND_DIR = Path(__file__).resolve().parents[2] / "backend"
if str(BACKEND_DIR) not in sys.path:
    sys.path.insert(0, str(BACKEND_DIR))


def _seed_mechanical(db_path: Path) -> None:
    conn = sqlite3.connect(db_path)
    try:
        conn.executescript(
            """
            CREATE TABLE orgs (
                org_id TEXT PRIMARY KEY, org_name TEXT, industry TEXT,
                created_at TEXT DEFAULT (datetime('now'))
            );
            INSERT INTO orgs (org_id, org_name, industry)
            VALUES ('mech_org', 'Mech', 'mechanical_manufacturing');

            CREATE TABLE fact_sales_order (
                id INTEGER PRIMARY KEY AUTOINCREMENT, order_id TEXT,
                product_id INTEGER, customer_id INTEGER, order_date TEXT,
                revenue REAL DEFAULT 0, channel TEXT
            );
            -- May 2026 (current period): product 1 drives the rise
            INSERT INTO fact_sales_order (order_id,product_id,customer_id,order_date,revenue,channel) VALUES
              ('SO-1',1,101,'2026-05-05',5000000,'direct'),
              ('SO-2',1,102,'2026-05-12',3000000,'export'),
              ('SO-3',2,103,'2026-05-20',1000000,'direct'),
              ('SO-4',1,101,'2026-04-05',1000000,'direct'),
              ('SO-5',2,103,'2026-04-18',900000,'direct');
            """
        )
        conn.commit()
    finally:
        conn.close()


def _run_mech(db_path: Path, monkeypatch, **kwargs):
    import agents.investigation as inv
    from request_context import RequestContext, request_context_scope

    monkeypatch.setattr(inv.settings, "DATA_CONNECTOR", "sqlite", raising=False)
    monkeypatch.setattr(inv.settings, "DATABASE_URL", "", raising=False)
    monkeypatch.setattr(inv.settings, "ENABLE_RAG", False, raising=False)
    with request_context_scope(RequestContext(org_id="mech_org")):
        return inv.run_investigation(
            metric="sales_revenue", period="05/2026",
            db_path=str(db_path), tenant_id="mech_org", **kwargs
        )


def test_drivers_bounded_and_ranked(tmp_path, monkeypatch):
    db = tmp_path / "m.db"
    _seed_mechanical(db)
    res = _run_mech(db, monkeypatch)
    assert "error" not in res
    assert res["template"] == "mechanical_manufacturing"
    assert len(res["drivers"]) <= 3
    contribs = [abs(d["contribution"]) for d in res["drivers"]]
    assert contribs == sorted(contribs, reverse=True)  # ranked by |contribution|
    # current (May, 9.0M) > previous (April, 1.9M)
    assert res["variance"]["current_value"] > res["variance"]["previous_value"]


def test_evidence_classes_and_no_invented_numbers(tmp_path, monkeypatch):
    db = tmp_path / "m.db"
    _seed_mechanical(db)
    res = _run_mech(db, monkeypatch)
    classes = {it["evidence_class"] for it in res["evidence"]}
    assert classes  # non-empty
    assert classes <= {"observed", "inferred", "unknown"}
    assert any(it["evidence_class"] == "observed" for it in res["evidence"])

    # Every number in an "observed" statement must be a driver's share_pct — never invented.
    driver_shares = {
        round(d["share_pct"], 1) for d in res["drivers"] if d["share_pct"] is not None
    }
    for it in res["evidence"]:
        if it["evidence_class"] != "observed":
            continue
        for token in re.findall(r"-?\d+\.\d+", it["statement"]):
            assert float(token) in driver_shares


def test_actions_and_unknowns_bounded(tmp_path, monkeypatch):
    db = tmp_path / "m.db"
    _seed_mechanical(db)
    res = _run_mech(db, monkeypatch)
    assert len(res["actions"]) <= 3
    assert all("next_step" in a and a.get("owner_role") for a in res["actions"])
    # RAG disabled + no data-health artifact → unknowns flags the missing evidence.
    assert any("tài liệu" in u or "chất lượng" in u for u in res["unknowns"])


def test_degrade_to_original_on_forced_failure(tmp_path, monkeypatch):
    db = tmp_path / "m.db"
    _seed_mechanical(db)
    import agents.investigation as inv

    def _boom(**kwargs):
        raise RuntimeError("forced enrichment failure")

    monkeypatch.setattr(inv, "rank_drivers", _boom)
    res = _run_mech(db, monkeypatch)
    # Baseline returned UNCORRUPTED — never a half-built artifact, never an error.
    assert res["degraded"] is True
    assert "error" not in res
    assert res["variance"]["current_value"] > 0
    assert res["narrative"]
    assert res["drivers"] == []
    assert res["contributors"] == []


def test_six_part_artifact_is_additive(tmp_path, monkeypatch):
    db = tmp_path / "m.db"
    _seed_mechanical(db)
    import agents.investigation as inv
    from request_context import RequestContext, request_context_scope

    monkeypatch.setattr(inv.settings, "DATA_CONNECTOR", "sqlite", raising=False)
    monkeypatch.setattr(inv.settings, "DATABASE_URL", "", raising=False)
    monkeypatch.setattr(inv.settings, "ENABLE_RAG", False, raising=False)
    monkeypatch.setattr("artifact_store.settings.DATA_CONNECTOR", "sqlite", raising=False)
    monkeypatch.setattr("artifact_store.settings.DB_PATH", str(db), raising=False)
    monkeypatch.setattr("artifact_store.get_current_org_id", lambda *a, **k: "mech_org")
    monkeypatch.setattr("artifact_store.get_current_user_id", lambda *a, **k: "agent:inv")

    with request_context_scope(RequestContext(org_id="mech_org")):
        result = inv.run_and_create_artifact(
            metric="sales_revenue", period="05/2026", db_path=str(db), tenant_id="mech_org"
        )
    content = result["content"]
    # existing shape preserved (control-plane reads these)
    assert content["narrative"] and content["findings"]
    assert "variance" in content and "contributors" in content
    # 6-part additive fields
    for key in ("observed", "drivers", "evidence_items", "confidence", "actions", "unknowns"):
        assert key in content
    assert content["confidence"].get("level") in {"high", "medium", "low"}


@pytest.mark.postgres
def test_decomposition_sql_runs_on_postgres():
    """The new decomposition SQL must execute on real Postgres (portability gate)."""
    url = os.environ.get("TEST_DATABASE_URL") or os.environ.get("DATABASE_URL")
    if not url:
        pytest.skip("no Postgres DATABASE_URL for the postgres lane")
    import psycopg

    from agents.investigation_decomposition import rank_drivers

    table = "tmp_inv_decomp_pg"
    with psycopg.connect(url, connect_timeout=10) as conn:
        with conn.cursor() as cur:
            cur.execute(f'DROP TABLE IF EXISTS "{table}"')
            cur.execute(f'CREATE TABLE "{table}" (member_col text, val double precision, d date)')
            cur.execute(
                f'INSERT INTO "{table}" (member_col, val, d) VALUES '
                "('A', 100, '2026-05-05'), ('A', 50, '2026-04-05'), "
                "('B', 30, '2026-05-06'), ('B', 25, '2026-04-06')"
            )
        conn.commit()

    def run_sql(sql: str) -> list[dict]:
        with psycopg.connect(url, connect_timeout=10) as conn:
            with conn.cursor() as cur:
                cur.execute(sql)
                cols = [c[0] for c in cur.description]
                return [dict(zip(cols, row)) for row in cur.fetchall()]

    try:
        drivers = rank_drivers(
            table=table, value_column="val", date_column="d",
            group_columns=("member_col",),
            period_current=("2026-05-01", "2026-06-01"),
            period_previous=("2026-04-01", "2026-05-01"),
            run_sql=run_sql,
        )
        assert drivers, "decomposition SQL produced no drivers on Postgres"
        # A: 100-50 = +50 (largest mover); B: 30-25 = +5
        assert drivers[0].member == "A"
        assert drivers[0].contribution == 50.0
    finally:
        with psycopg.connect(url, connect_timeout=10) as conn:
            with conn.cursor() as cur:
                cur.execute(f'DROP TABLE IF EXISTS "{table}"')
            conn.commit()
