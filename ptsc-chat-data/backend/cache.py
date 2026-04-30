import diskcache
import hashlib
import json
from typing import Any

from config import settings

cache = diskcache.Cache(settings.CACHE_DIR)
CACHE_KEY_VERSION = "sql-v7-intent-temporal-riskfx"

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
