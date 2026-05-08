import diskcache
import hashlib
import json
from pathlib import Path
from typing import Any

from config import settings

cache = diskcache.Cache(settings.CACHE_DIR)
CACHE_KEY_VERSION = "sql-v9-fc-heuristic-labels"
CACHE_VERSION_LOCK_FILE = Path(settings.CACHE_DIR) / "cache_key_version.lock"

def _normalize_cache_meta(cache_meta: dict[str, Any] | None) -> str:
    if not cache_meta:
        return "{}"
    try:
        return json.dumps(cache_meta, ensure_ascii=False, sort_keys=True, separators=(",", ":"))
    except Exception:
        return json.dumps({"fallback": str(cache_meta)}, ensure_ascii=False, sort_keys=True, separators=(",", ":"))


def get_cache_key(query: str, cache_meta: dict[str, Any] | None = None) -> str:
    normalized_meta = _normalize_cache_meta(cache_meta)
    scoped = f"{CACHE_KEY_VERSION}:{query.strip().lower()}:{normalized_meta}"
    return hashlib.sha256(scoped.encode()).hexdigest()

def get_query_cache(query: str, cache_meta: dict[str, Any] | None = None):
    return cache.get(get_cache_key(query, cache_meta=cache_meta))

def set_query_cache(query: str, data: dict, ttl: int = settings.CACHE_TTL_SECONDS, cache_meta: dict[str, Any] | None = None):
    cache.set(get_cache_key(query, cache_meta=cache_meta), data, expire=ttl)


def _stable_json(value: Any) -> str:
    try:
        return json.dumps(value, ensure_ascii=False, sort_keys=True, separators=(",", ":"))
    except Exception:
        return json.dumps({"fallback": str(value)}, ensure_ascii=False, sort_keys=True, separators=(",", ":"))


def get_named_cache_key(namespace: str, payload: dict[str, Any]) -> str:
    scoped = f"{CACHE_KEY_VERSION}:{namespace}:{_stable_json(payload)}"
    return hashlib.sha256(scoped.encode("utf-8")).hexdigest()


def get_named_cache(namespace: str, payload: dict[str, Any]) -> Any:
    return cache.get(get_named_cache_key(namespace, payload))


def set_named_cache(namespace: str, payload: dict[str, Any], value: Any, ttl: int) -> None:
    cache.set(get_named_cache_key(namespace, payload), value, expire=ttl)


def validate_cache_version_lock() -> dict[str, Any]:
    CACHE_VERSION_LOCK_FILE.parent.mkdir(parents=True, exist_ok=True)
    if not CACHE_VERSION_LOCK_FILE.exists():
        CACHE_VERSION_LOCK_FILE.write_text(CACHE_KEY_VERSION, encoding="utf-8")
        return {
            "status": "ok",
            "code_version": CACHE_KEY_VERSION,
            "locked_version": CACHE_KEY_VERSION,
            "cache_dir": str(Path(settings.CACHE_DIR)),
            "message": "Cache version lock initialized.",
        }

    locked_version = CACHE_VERSION_LOCK_FILE.read_text(encoding="utf-8").strip()
    if locked_version == CACHE_KEY_VERSION:
        return {
            "status": "ok",
            "code_version": CACHE_KEY_VERSION,
            "locked_version": locked_version,
            "cache_dir": str(Path(settings.CACHE_DIR)),
            "message": "Cache version lock matches code.",
        }

    return {
        "status": "warning",
        "code_version": CACHE_KEY_VERSION,
        "locked_version": locked_version,
        "cache_dir": str(Path(settings.CACHE_DIR)),
        "message": "Cache version lock differs from code. Clear .cache/ or update the lock after verifying demo answers.",
    }


def refresh_cache_version_lock() -> None:
    CACHE_VERSION_LOCK_FILE.parent.mkdir(parents=True, exist_ok=True)
    CACHE_VERSION_LOCK_FILE.write_text(CACHE_KEY_VERSION, encoding="utf-8")
