from __future__ import annotations

import json
import logging
from pathlib import Path
from typing import Any

from config import settings
from observability import utcnow_iso

logger = logging.getLogger(__name__)


def _yaml_module():
    try:
        import yaml  # type: ignore

        return yaml
    except Exception:
        return None


def overrides_dir() -> Path:
    base = Path(str(settings.TENANT_OVERRIDE_DIR or "./tenant_overrides").strip() or "./tenant_overrides")
    if not base.is_absolute():
        base = Path(__file__).resolve().parents[1] / base
    base.mkdir(parents=True, exist_ok=True)
    return base


def override_file_path(org_id: str) -> Path:
    safe_org = str(org_id or "").strip() or "default"
    return overrides_dir() / f"{safe_org}.yml"


def load_override_payload(org_id: str) -> dict[str, Any]:
    path = override_file_path(org_id)
    if not path.exists():
        return {}

    raw = path.read_text(encoding="utf-8").strip()
    if not raw:
        return {}

    yaml = _yaml_module()
    try:
        if yaml is not None:
            data = yaml.safe_load(raw)
        else:
            data = json.loads(raw)
    except Exception:
        return {}
    return data or {}


def save_override_payload(org_id: str, payload: dict[str, Any]) -> Path:
    normalized = dict(payload or {})
    normalized["org_id"] = str(org_id or "").strip() or "default"
    normalized["updated_at"] = utcnow_iso()
    path = override_file_path(org_id)

    yaml = _yaml_module()
    if yaml is not None:
        serialized = yaml.safe_dump(normalized, sort_keys=False, allow_unicode=True)
    else:
        serialized = json.dumps(normalized, ensure_ascii=False, indent=2)
    path.write_text(serialized, encoding="utf-8")

    # Observability (moat M1 gate): on the Postgres connector this file lives on
    # the ephemeral Railway container FS (no volume) → it is wiped on the next
    # deploy, silently reverting the override to the template default. Make the
    # non-durable write LOUD until this override class migrates into org_memory.
    # See docs/audit/durability-class-sweep-2026-07-02.md.
    if str(settings.DATA_CONNECTOR or "").strip().lower() == "postgres":
        logger.warning(
            "tenant_override_ephemeral_write org_id=%s path=%s — non-durable on Postgres, "
            "lost on next deploy (see durability-class-sweep-2026-07-02)",
            normalized["org_id"],
            path,
        )
        try:
            import sentry_sdk

            sentry_sdk.capture_message("tenant_override_ephemeral_write", level="warning")
        except Exception:
            pass

    # Invalidate per-org query-cache and template LRU caches so callers see
    # the new override immediately without a process restart.
    try:
        from cache import bump_org_cache_version
        bump_org_cache_version(normalized["org_id"])
    except Exception:
        pass

    return path
