from __future__ import annotations

from pathlib import Path

from config import settings
from org_store import get_org


def dataset_root_dir() -> Path:
    base = Path(str(settings.TENANT_DATASET_DIR or "./tenant_datasets").strip() or "./tenant_datasets")
    if not base.is_absolute():
        base = Path(__file__).resolve().parents[1] / base
    base.mkdir(parents=True, exist_ok=True)
    return base


def org_dataset_dir(org_id: str) -> Path:
    path = dataset_root_dir() / (str(org_id or "").strip() or "default")
    path.mkdir(parents=True, exist_ok=True)
    return path


def build_dataset_db_path(org_id: str, template_slug: str, batch_id: str) -> Path:
    slug = str(template_slug or "").strip() or "dataset"
    name = str(batch_id or "import").strip() or "import"
    return org_dataset_dir(org_id) / f"{slug}-{name}.db"


def trial_demo_db_path() -> str:
    """Shared, read-only heavy_industry demo dataset for trial orgs.

    Trial orgs have no per-tenant data — especially on the Postgres platform,
    where per-tenant seeding is deferred — so every trial reads the canonical
    demo SQLite that the app seeds at startup (main lifespan -> mock_data.init_db
    on settings.DB_PATH). Using settings.DB_PATH guarantees we point at the
    actually-seeded file regardless of deployment layout. Queries are SELECT-only
    so the shared file is never mutated. Overridable via TRIAL_DEMO_DB_PATH.
    """
    override = str(getattr(settings, "TRIAL_DEMO_DB_PATH", "") or "").strip()
    if override:
        return override
    db_path = str(settings.DB_PATH or "").strip()
    if db_path:
        return db_path
    return str(Path(__file__).resolve().parents[1] / "ptsc_demo.db")


def resolve_workspace_db_path(base_db_path: str, org_id: str | None) -> str:
    if str(settings.DATA_CONNECTOR or "").strip().lower() != "sqlite":
        return base_db_path
    resolved_org_id = str(org_id or "").strip()
    if not resolved_org_id or resolved_org_id == "default":
        return base_db_path
    org = get_org(resolved_org_id)
    candidate = str((org or {}).get("active_sqlite_db_path") or "").strip()
    if candidate and Path(candidate).exists():
        return candidate
    return base_db_path
