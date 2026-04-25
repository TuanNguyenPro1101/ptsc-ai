import diskcache
import hashlib
from config import settings

cache = diskcache.Cache(settings.CACHE_DIR)
CACHE_KEY_VERSION = "sql-v5-entity-lineage-memory"

def get_cache_key(query: str) -> str:
    scoped = f"{CACHE_KEY_VERSION}:{query.strip().lower()}"
    return hashlib.sha256(scoped.encode()).hexdigest()

def get_query_cache(query: str):
    return cache.get(get_cache_key(query))

def set_query_cache(query: str, data: dict, ttl: int = settings.CACHE_TTL_SECONDS):
    cache.set(get_cache_key(query), data, expire=ttl)
