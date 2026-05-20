"""Trial orgs must NOT trigger per-tenant Postgres schema provisioning — they
query the shared read-only demo dataset. Regression for the production crash
'Unknown industry template heavy_industry: /app/templates/.../schema.sql not
found' that blocked trial signup (provision_tenant on every org)."""
import sys
from pathlib import Path
from unittest.mock import MagicMock

BACKEND_DIR = Path(__file__).resolve().parents[2] / "backend"
if str(BACKEND_DIR) not in sys.path:
    sys.path.insert(0, str(BACKEND_DIR))

import org_store
import tenant_provisioner


def _stub_postgres(monkeypatch) -> list[str]:
    """Stub the Postgres write path; return the list that records provision calls."""
    provisioned: list[str] = []
    monkeypatch.setattr(org_store.settings, "DATA_CONNECTOR", "postgres")
    monkeypatch.setattr(tenant_provisioner, "provision_tenant",
                        lambda org_id, **kw: provisioned.append(org_id))

    fake_conn = MagicMock()
    cm = MagicMock()
    cm.__enter__.return_value = fake_conn
    cm.__exit__.return_value = False
    monkeypatch.setattr(org_store, "_postgres_connect", lambda: cm)
    monkeypatch.setattr(org_store, "ensure_org_tables_postgres", lambda conn: None)
    monkeypatch.setattr(org_store, "ensure_org_tables", lambda: None)
    monkeypatch.setattr(org_store, "get_org", lambda org_id: {"org_id": org_id, "plan": "trial"})
    return provisioned


def test_trial_org_skips_postgres_provisioning(monkeypatch) -> None:
    provisioned = _stub_postgres(monkeypatch)

    org_store.create_org_with_admin(
        user_id="trial@example.com", user_email="trial@example.com",
        org_id="org_trial_skip", org_name="", industry="heavy_industry",
        role="trial", plan="trial",
    )

    assert provisioned == []  # no schema provisioning for trial


def test_non_trial_org_still_provisions_postgres_schema(monkeypatch) -> None:
    provisioned = _stub_postgres(monkeypatch)

    org_store.create_org_with_admin(
        user_id="paid@example.com", user_email="paid@example.com",
        org_id="org_paid", org_name="", industry="heavy_industry",
        role="admin", plan="growth",
    )

    assert provisioned == ["org_paid"]  # activated/paid orgs still get a tenant schema
