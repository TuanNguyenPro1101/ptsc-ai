"""Trial workspace seeding — verify the post-signup helper copies the demo seed
DB and sets orgs.active_sqlite_db_path.
"""
from __future__ import annotations

import shutil
import sqlite3
import sys
from pathlib import Path

import pytest

BACKEND_DIR = Path(__file__).resolve().parents[2] / "backend"
if str(BACKEND_DIR) not in sys.path:
    sys.path.insert(0, str(BACKEND_DIR))

import main
from org_store import create_org_with_admin
from trial_workspace import seed_trial_workspace


def _seed_origin() -> Path:
    return Path(__file__).resolve().parents[2] / "ptsc_demo.db"


def test_seed_copies_demo_db_and_sets_path(tmp_path, monkeypatch) -> None:
    """Happy path: trial signup → seed helper copies demo DB and updates orgs row."""
    org_db = tmp_path / "ops.db"
    tenant_dir = tmp_path / "tenant_datasets"
    monkeypatch.setattr(main, "DB_PATH", str(org_db))
    monkeypatch.setattr(main.settings, "DB_PATH", str(org_db))
    monkeypatch.setattr(main.settings, "DATA_CONNECTOR", "sqlite")
    monkeypatch.setattr(main.settings, "TENANT_DATASET_DIR", str(tenant_dir))

    create_org_with_admin(
        user_id="trial@example.com",
        user_email="trial@example.com",
        org_id="org_trial1",
        org_name="Trial One",
        industry="heavy_industry",
        role="trial",
        plan="trial",
    )

    result = seed_trial_workspace(org_id="org_trial1", db_path=str(org_db))

    assert result["seeded"] is True
    assert result["reason"] == "ok"
    seeded_path = Path(result["active_sqlite_db_path"])
    assert seeded_path.exists()
    assert seeded_path.stat().st_size == _seed_origin().stat().st_size

    conn = sqlite3.connect(str(org_db))
    try:
        row = conn.execute(
            "SELECT active_sqlite_db_path, active_imported_at, active_import_batch_id FROM orgs WHERE org_id = ?",
            ("org_trial1",),
        ).fetchone()
    finally:
        conn.close()
    assert row is not None
    assert row[0] == str(seeded_path)
    assert row[1]  # active_imported_at set
    assert row[2].startswith("trial_seed_")


def test_seed_is_idempotent(tmp_path, monkeypatch) -> None:
    """Re-running on an already-seeded org → no-op, no file rewrite."""
    org_db = tmp_path / "ops.db"
    tenant_dir = tmp_path / "tenant_datasets"
    monkeypatch.setattr(main, "DB_PATH", str(org_db))
    monkeypatch.setattr(main.settings, "DB_PATH", str(org_db))
    monkeypatch.setattr(main.settings, "DATA_CONNECTOR", "sqlite")
    monkeypatch.setattr(main.settings, "TENANT_DATASET_DIR", str(tenant_dir))

    create_org_with_admin(
        user_id="trial@example.com",
        user_email="trial@example.com",
        org_id="org_trial2",
        org_name="Trial Two",
        industry="heavy_industry",
        role="trial",
        plan="trial",
    )

    first = seed_trial_workspace(org_id="org_trial2", db_path=str(org_db))
    assert first["seeded"] is True

    second = seed_trial_workspace(org_id="org_trial2", db_path=str(org_db))
    assert second["seeded"] is False
    assert second["reason"] == "already_seeded"


def test_seed_skips_postgres_mode(tmp_path, monkeypatch) -> None:
    """Postgres mode is handled by tenant_provisioner separately."""
    monkeypatch.setattr(main.settings, "DATA_CONNECTOR", "postgres")
    result = seed_trial_workspace(org_id="org_x", db_path=str(tmp_path / "ops.db"))
    assert result["seeded"] is False
    assert result["reason"] == "postgres_mode_deferred"


def test_seed_handles_missing_demo_db(tmp_path, monkeypatch) -> None:
    """Defensive: if the canonical demo DB is missing, helper returns gracefully."""
    import trial_workspace as tw_mod

    monkeypatch.setattr(main.settings, "DATA_CONNECTOR", "sqlite")
    monkeypatch.setattr(tw_mod, "_demo_seed_path", lambda: tmp_path / "nonexistent.db")
    result = seed_trial_workspace(org_id="org_y", db_path=str(tmp_path / "ops.db"))
    assert result["seeded"] is False
    assert result["reason"] == "seed_db_missing"


# ── trial RAG corpus (#2a): auto-ingest capped at 2 docs ────────────────────────

def test_ingest_sample_corpus_noop_when_rag_disabled(monkeypatch) -> None:
    import template_catalog as tc

    monkeypatch.setattr(tc.settings, "ENABLE_RAG", False)
    result = tc.ingest_sample_corpus("org_trial", "heavy_industry", limit=2)
    assert result["ingested"] == 0
    assert result["reason"] == "rag_disabled"


def test_ingest_sample_corpus_respects_limit(monkeypatch) -> None:
    """With RAG enabled, trial ingest must stop at the 2-doc cap and skip README."""
    import template_catalog as tc

    monkeypatch.setattr(tc.settings, "ENABLE_RAG", True)
    seen: list[str] = []

    def _fake_ingest(path, *, tenant_id, metadata):
        seen.append(Path(path).name)
        return {"doc_id": Path(path).name}

    monkeypatch.setattr(tc, "ingest_document", _fake_ingest)
    result = tc.ingest_sample_corpus("org_trial", "heavy_industry", limit=2)
    assert result["ingested"] == 2
    assert len(seen) == 2
    assert all(name.lower() != "readme.md" for name in seen)


def test_ingest_sample_corpus_filenames_selects_exact_docs(monkeypatch) -> None:
    """Trial seeds the specific docs that back the showcase RAG/fusion questions."""
    import template_catalog as tc

    monkeypatch.setattr(tc.settings, "ENABLE_RAG", True)
    seen: list[str] = []
    monkeypatch.setattr(tc, "ingest_document", lambda p, *, tenant_id, metadata: seen.append(Path(p).name) or {"doc_id": Path(p).name})
    wanted = ("hop_dong_dich_vu_ky_thuat_dau_khi.md", "quy_che_thanh_toan_nha_thau.md")
    result = tc.ingest_sample_corpus("org_trial", "heavy_industry", limit=2, filenames=wanted)
    assert result["ingested"] == 2
    assert seen == list(wanted)


def _apply_template(monkeypatch, plan: str):
    """Run apply_template_to_org with bootstrap on, capturing whether sample
    corpus was ingested. DB writes are stubbed."""
    import template_catalog as tc
    import org_store

    monkeypatch.setattr(tc.settings, "ENABLE_RAG", True)
    monkeypatch.setattr(org_store, "get_org", lambda oid: {"org_id": oid, "industry": "heavy_industry", "plan": plan})
    monkeypatch.setattr(tc, "update_org_profile", lambda **kw: {"org_id": kw.get("org_id"), "industry": kw.get("industry"), "plan": plan})
    monkeypatch.setattr(org_store, "update_org_setup_state", lambda **kw: None)
    calls: list[str] = []
    monkeypatch.setattr(tc, "ingest_sample_corpus", lambda oid, slug, **kw: calls.append(slug) or {"ingested": 1, "skipped": [], "reason": "ok"})
    payload = tc.apply_template_to_org(org_id="org_x", template_slug="heavy_industry", bootstrap_sample_corpus=True, mode="keep")
    return calls, payload


def test_paid_workspace_does_not_seed_sample_corpus(monkeypatch) -> None:
    calls, payload = _apply_template(monkeypatch, plan="active")
    assert calls == [], "paid/activated workspace must NOT auto-seed sample corpus"
    assert any("paid workspaces upload their own" in n for n in payload.get("notes", []))


def test_trial_workspace_still_seeds_sample_corpus(monkeypatch) -> None:
    calls, _ = _apply_template(monkeypatch, plan="trial")
    assert calls == ["heavy_industry"], "trial workspace should still seed sample corpus"
