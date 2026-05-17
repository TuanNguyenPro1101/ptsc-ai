"""Governance smoke: provisions a test tenant and runs 8 lifecycle steps.

Usage:
    export SMOKE_BASE_URL=http://localhost:8000  # default
    export SMOKE_API_KEY=<your-app-api-key>      # if APP_API_KEY is set on server
    export SMOKE_DB_PATH=ptsc_demo.db            # for audit log assertions (local only)
    export SMOKE_STRIPE_WEBHOOK_SECRET=<secret>  # for Stripe idempotency test
    python scripts/governance_smoke.py

Exit code 0 = all steps passed. Non-zero = at least one failure.
"""
from __future__ import annotations

import hashlib
import hmac
import json
import os
import sqlite3
import sys
import time
import uuid
from pathlib import Path
from typing import Any

import httpx

# ── Config ──────────────────────────────────────────────────────────────────────
BASE_URL = os.environ.get("SMOKE_BASE_URL", "http://localhost:8000").rstrip("/")
API_KEY = os.environ.get("SMOKE_API_KEY", "")
DB_PATH = os.environ.get("SMOKE_DB_PATH", "")
STRIPE_SECRET = os.environ.get("SMOKE_STRIPE_WEBHOOK_SECRET", "")

# Unique test tenant (underscore-only — Postgres tenant_provisioner uses org_id
# directly as schema name and dashes break CREATE SCHEMA)
TS = int(time.time())
ORG_ID = f"smoke_{TS}"
USER_ID = str(uuid.uuid4())
USER_EMAIL = f"smoke-{TS}@orca-smoke.example"
NONADMIN_USER_ID = str(uuid.uuid4())

ROOT = Path(__file__).resolve().parents[1]
SAMPLE_EXCEL = ROOT / "templates" / "heavy_industry" / "excel_template.xlsx"

# ── State tracking ───────────────────────────────────────────────────────────────
_results: list[dict[str, Any]] = []
_last_query_id: str = ""  # captured from step4 for step5 feedback


def _record(step: str, passed: bool, detail: str = "") -> None:
    status = "PASS" if passed else "FAIL"
    _results.append({"step": step, "pass": passed, "detail": detail})
    print(f"  [{status}] {step}" + (f"  — {detail}" if detail else ""))


# ── Auth helpers ─────────────────────────────────────────────────────────────────
def _admin_headers() -> dict[str, str]:
    h: dict[str, str] = {
        "X-App-User": USER_ID,
        "X-App-Org-Id": ORG_ID,
        "X-App-Role": "Admin",
    }
    if API_KEY:
        h["X-App-Key"] = API_KEY
    return h


def _nonadmin_headers() -> dict[str, str]:
    h = _admin_headers()
    h["X-App-User"] = NONADMIN_USER_ID
    h["X-App-Role"] = "Finance Viewer"
    return h


def _stripe_sig(payload: str) -> str:
    ts = str(int(time.time()))
    signed = f"{ts}.{payload}".encode("utf-8")
    sig = hmac.new(STRIPE_SECRET.encode("utf-8"), signed, hashlib.sha256).hexdigest()
    return f"t={ts},v1={sig}"


# ── DB assertions (local SQLite only — skipped if SMOKE_DB_PATH unset) ────────────
# audit_log schema has no `action` column; we assert by tenant_id presence
# only on steps that actually write audit (query). feedback writes to a
# separate `feedback` table, not audit_log.
def _check_audit_row_for_query(query_id: str) -> None:
    if not DB_PATH or not Path(DB_PATH).exists() or not query_id:
        return
    try:
        conn = sqlite3.connect(DB_PATH)
        conn.row_factory = sqlite3.Row
        row = conn.execute(
            "SELECT id FROM audit_log WHERE tenant_id=? AND query_id=? LIMIT 1",
            (ORG_ID, query_id),
        ).fetchone()
        conn.close()
        if row:
            _record(f"audit:query[{query_id[:8]}]", True)
        else:
            _record(f"audit:query[{query_id[:8]}]", False, f"no audit_log row for tenant={ORG_ID} query_id={query_id}")
    except Exception as exc:
        _record("audit:query", False, str(exc))


def _check_feedback_row() -> None:
    if not DB_PATH or not Path(DB_PATH).exists():
        return
    try:
        conn = sqlite3.connect(DB_PATH)
        conn.row_factory = sqlite3.Row
        row = conn.execute(
            "SELECT id FROM feedback WHERE tenant_id=? ORDER BY created_at DESC LIMIT 1",
            (ORG_ID,),
        ).fetchone()
        conn.close()
        if row:
            _record("feedback:row", True)
        else:
            _record("feedback:row", False, f"no feedback row for tenant={ORG_ID}")
    except Exception as exc:
        _record("feedback:row", False, str(exc))


# ── Steps ────────────────────────────────────────────────────────────────────────
def step1_signup(client: httpx.Client) -> bool:
    print("\nStep 1 — POST /api/auth/post-signup")
    headers: dict[str, str] = {}
    if API_KEY:
        headers["X-App-Key"] = API_KEY
    try:
        r = client.post(
            f"{BASE_URL}/api/auth/post-signup",
            json={
                "user_id": USER_ID,
                "email": USER_EMAIL,
                "org_id": ORG_ID,
                "org_name": f"Smoke Test Org {TS}",
                "industry": "heavy_industry",
                "role": "admin",  # lowercase per AuthPostSignupRequest Literal
                "plan": "trial",
            },
            headers=headers,
        )
        ok = r.status_code == 200
        _record("signup", ok, f"HTTP {r.status_code}" if not ok else "")
        return ok
    except Exception as exc:
        _record("signup", False, str(exc))
        return False


def step2_apply_template(client: httpx.Client) -> bool:
    print("\nStep 2 — POST /api/orgs/current/template")
    try:
        r = client.post(
            f"{BASE_URL}/api/orgs/current/template",
            json={"template_slug": "heavy_industry", "bootstrap_sample_corpus": False},
            headers=_admin_headers(),
        )
        ok = r.status_code == 200
        _record("apply_template", ok, f"HTTP {r.status_code}" if not ok else "")
        return ok
    except Exception as exc:
        _record("apply_template", False, str(exc))
        return False


def step3_import_data(client: httpx.Client) -> bool:
    print("\nStep 3 — POST /api/orgs/current/data/import")
    if not SAMPLE_EXCEL.exists():
        _record("data_import", False, f"sample Excel not found: {SAMPLE_EXCEL}")
        return False
    try:
        with SAMPLE_EXCEL.open("rb") as fh:
            r = client.post(
                f"{BASE_URL}/api/orgs/current/data/import",
                files={"file": ("excel_template.xlsx", fh, "application/vnd.openxmlformats-officedocument.spreadsheetml.sheet")},
                headers=_admin_headers(),
                timeout=60,
            )
        ok = r.status_code == 200
        detail = ""
        if not ok:
            try:
                detail = f"HTTP {r.status_code}: {r.json().get('detail') or r.text[:200]}"
            except Exception:
                detail = f"HTTP {r.status_code}: {r.text[:200]}"
        _record("data_import", ok, detail)
        return ok
    except Exception as exc:
        _record("data_import", False, str(exc))
        return False


def step4_query(client: httpx.Client) -> bool:
    global _last_query_id
    print("\nStep 4 — POST /api/query")
    try:
        r = client.post(
            f"{BASE_URL}/api/query",
            json={"question": "Top 5 dự án có doanh thu cao nhất?", "session_id": f"smoke-{TS}"},
            headers=_admin_headers(),
            timeout=30,
        )
        ok = r.status_code == 200
        _record("query", ok, f"HTTP {r.status_code}" if not ok else "")
        if ok:
            try:
                _last_query_id = str(r.json().get("query_id") or "")
            except Exception:
                _last_query_id = ""
            _check_audit_row_for_query(_last_query_id)
        return ok
    except Exception as exc:
        _record("query", False, str(exc))
        return False


def step5_feedback(client: httpx.Client) -> bool:
    print("\nStep 5 — POST /api/feedback")
    if not _last_query_id:
        _record("feedback", False, "no query_id captured from step4")
        return False
    try:
        r = client.post(
            f"{BASE_URL}/api/feedback",
            json={"query_id": _last_query_id, "rating": "up", "reason": "smoke test"},
            headers=_admin_headers(),
        )
        ok = r.status_code == 200
        _record("feedback", ok, f"HTTP {r.status_code}" if not ok else "")
        if ok:
            _check_feedback_row()
        return ok
    except Exception as exc:
        _record("feedback", False, str(exc))
        return False


def step6_export(client: httpx.Client) -> bool:
    print("\nStep 6 — GET /api/orgs/current/export (admin-only)")
    try:
        r = client.get(f"{BASE_URL}/api/orgs/current/export", headers=_admin_headers())
        ok = r.status_code == 200
        _record("export", ok, f"HTTP {r.status_code}" if not ok else "")
        return ok
    except Exception as exc:
        _record("export", False, str(exc))
        return False


def step7_audit_prune(client: httpx.Client) -> bool:
    print("\nStep 7 — POST /api/orgs/current/audit/prune (admin-only, dry_run)")
    try:
        r = client.post(
            f"{BASE_URL}/api/orgs/current/audit/prune?dry_run=true",
            headers=_admin_headers(),
        )
        ok = r.status_code == 200
        _record("audit_prune", ok, f"HTTP {r.status_code}" if not ok else "")
        return ok
    except Exception as exc:
        _record("audit_prune", False, str(exc))
        return False


def step8_delete(client: httpx.Client) -> bool:
    print("\nStep 8 — DELETE /api/orgs/current (admin-only, cleanup)")
    try:
        r = client.delete(f"{BASE_URL}/api/orgs/current", headers=_admin_headers())
        ok = r.status_code == 200
        _record("delete_org", ok, f"HTTP {r.status_code}" if not ok else "")
        return ok
    except Exception as exc:
        _record("delete_org", False, str(exc))
        return False


def rbac_test(client: httpx.Client) -> None:
    print("\nRBAC — non-admin (Finance Viewer) must get 403 on export + audit_prune")
    try:
        r = client.get(f"{BASE_URL}/api/orgs/current/export", headers=_nonadmin_headers())
        _record("rbac:export_403", r.status_code == 403, f"got HTTP {r.status_code}")
    except Exception as exc:
        _record("rbac:export_403", False, str(exc))
    try:
        r = client.post(
            f"{BASE_URL}/api/orgs/current/audit/prune",
            headers=_nonadmin_headers(),
        )
        _record("rbac:prune_403", r.status_code == 403, f"got HTTP {r.status_code}")
    except Exception as exc:
        _record("rbac:prune_403", False, str(exc))
    try:
        r = client.delete(f"{BASE_URL}/api/orgs/current", headers=_nonadmin_headers())
        _record("rbac:delete_403", r.status_code == 403, f"got HTTP {r.status_code}")
    except Exception as exc:
        _record("rbac:delete_403", False, str(exc))


def stripe_idempotency_test(client: httpx.Client) -> None:
    print("\nStripe — webhook idempotency (same event_id sent twice)")
    if not STRIPE_SECRET:
        print("  [SKIP] SMOKE_STRIPE_WEBHOOK_SECRET not set — skipping Stripe idempotency test")
        return
    event_id = f"evt_smoke_{TS}"
    payload = json.dumps({
        "id": event_id,
        "type": "customer.subscription.updated",
        "data": {
            "object": {
                "id": f"sub_smoke_{TS}",
                "customer": f"cus_smoke_{TS}",
                "status": "active",
                "items": {"data": [{"price": {"id": ""}}]},
            }
        },
    })
    headers = {"Content-Type": "application/json", "Stripe-Signature": _stripe_sig(payload)}
    try:
        r1 = client.post(f"{BASE_URL}/api/webhooks/stripe", content=payload.encode(), headers=headers)
        time.sleep(0.1)
        headers["Stripe-Signature"] = _stripe_sig(payload)
        r2 = client.post(f"{BASE_URL}/api/webhooks/stripe", content=payload.encode(), headers=headers)
        first_ok = r1.status_code == 200
        second_is_dedup = r2.status_code == 200 and r2.json().get("reason") == "duplicate_event_id"
        _record("stripe:first_processed", first_ok, f"HTTP {r1.status_code}")
        _record("stripe:second_deduped", second_is_dedup, f"HTTP {r2.status_code} body={r2.text[:100]}")
    except Exception as exc:
        _record("stripe:idempotency", False, str(exc))


# ── Main ─────────────────────────────────────────────────────────────────────────
def main() -> int:
    print(f"ORCA Governance Smoke  base={BASE_URL}  org={ORG_ID}")
    if not DB_PATH:
        print("  Note: SMOKE_DB_PATH not set — audit_log assertions skipped")

    # Verify server is up
    try:
        r = httpx.get(f"{BASE_URL}/api/health", timeout=5)
        if r.status_code not in {200, 204}:
            print(f"Server health check failed: HTTP {r.status_code}")
            return 1
    except Exception as exc:
        print(f"Cannot reach server at {BASE_URL}: {exc}")
        return 1

    # RBAC test uses a separate org (the smoke org will be deleted; we test governance
    # on any accessible endpoint before org teardown).
    with httpx.Client(timeout=30) as client:
        # RBAC test first (before the smoke org is created/deleted)
        rbac_test(client)

        # Lifecycle steps
        if not step1_signup(client):
            print("\nFATAL: signup failed — aborting remaining steps")
            return 1
        step2_apply_template(client)
        step3_import_data(client)
        step4_query(client)
        step5_feedback(client)
        step6_export(client)
        step7_audit_prune(client)

        # Stripe idempotency test (before org delete so server state is intact)
        stripe_idempotency_test(client)

        # Cleanup — always attempt even if prior steps failed
        step8_delete(client)

    passed = sum(1 for r in _results if r["pass"])
    failed = sum(1 for r in _results if not r["pass"])
    total = len(_results)
    print(f"\n{'='*50}")
    print(f"RESULT: {passed}/{total} PASS  {failed} FAIL")
    if failed:
        print("Failed steps:")
        for r in _results:
            if not r["pass"]:
                print(f"  - {r['step']}: {r['detail']}")
    return 0 if failed == 0 else 1


if __name__ == "__main__":
    sys.exit(main())
