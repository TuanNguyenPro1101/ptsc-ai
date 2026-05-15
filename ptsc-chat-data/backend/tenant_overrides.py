from __future__ import annotations

import json
from pathlib import Path
from typing import Any

from config import settings
from observability import utcnow_iso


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

    # Invalidate per-org query-cache and template LRU caches so callers see
    # the new override immediately without a process restart.
    try:
        from cache import bump_org_cache_version
        bump_org_cache_version(normalized["org_id"])
    except Exception:
        pass

    return path
