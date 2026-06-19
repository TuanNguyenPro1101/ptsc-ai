import diskcache
import hashlib
import json
import uuid
from typing import Any, Callable

from config import settings

cache = diskcache.Cache(settings.CACHE_DIR)
CACHE_KEY_VERSION = "sql-v85-chart-presentation-guards"

# Per-org in-process cache version. Bumped when semantic overrides change so old
# query-cache entries for that org become unreachable (different key).
_org_cache_versions: dict[str, int] = {}

# Hooks called on every bump — used by metric_registry to clear its LRU caches.
_lru_clear_hooks: list[Callable[[], None]] = []


def register_lru_clear_hook(fn: Callable[[], None]) -> None:
    """Register a function to call whenever any org's cache version is bumped."""
    _lru_clear_hooks.append(fn)


def bump_org_cache_version(org_id: str) -> None:
    """Increment the in-process cache version for org_id and fire LRU clear hooks."""
    resolved = str(org_id or "").strip() or "default"
    _org_cache_versions[resolved] = _org_cache_versions.get(resolved, 0) + 1
    for hook in _lru_clear_hooks:
        try:
            hook()
        except Exception:
            pass


def _current_org_id() -> str:
    try:
        from request_context import get_current_org_id

        return get_current_org_id()
    except Exception:
        return "default"


def _current_org_cache_version() -> int:
    return _org_cache_versions.get(_current_org_id(), 0)


def _normalize_cache_meta(cache_meta: dict[str, Any] | None) -> str:
    payload = dict(cache_meta or {})
    payload.setdefault("org_id", _current_org_id())
    payload.setdefault("cv", _current_org_cache_version())
    try:
        from data_version import current_org_data_version

        payload.setdefault("dv", current_org_data_version(payload["org_id"]))
    except Exception:
        # Fail-safe: a version-read error must never serve a stale cache hit.
        # Use a one-shot nonce so the caller recomputes instead of reusing cache.
        payload["dv_cache_miss"] = uuid.uuid4().hex
    try:
        return json.dumps(payload, ensure_ascii=False, sort_keys=True, separators=(",", ":"))
    except Exception:
        return json.dumps({"fallback": str(payload)}, ensure_ascii=False, sort_keys=True, separators=(",", ":"))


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
    scoped_payload = dict(payload or {})
    scoped_payload.setdefault("org_id", _current_org_id())
    scoped = f"{CACHE_KEY_VERSION}:{namespace}:{_stable_json(scoped_payload)}"
    return hashlib.sha256(scoped.encode("utf-8")).hexdigest()


def get_named_cache(namespace: str, payload: dict[str, Any]) -> Any:
    return cache.get(get_named_cache_key(namespace, payload))


def set_named_cache(namespace: str, payload: dict[str, Any], value: Any, ttl: int) -> None:
    cache.set(get_named_cache_key(namespace, payload), value, expire=ttl)
