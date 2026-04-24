import diskcache
import hashlib
from config import settings

cache = diskcache.Cache(settings.CACHE_DIR)

def get_cache_key(query: str) -> str:
    return hashlib.sha256(query.strip().lower().encode()).hexdigest()

def get_query_cache(query: str):
    return cache.get(get_cache_key(query))

def set_query_cache(query: str, data: dict, ttl: int = settings.CACHE_TTL_SECONDS):
    cache.set(get_cache_key(query), data, expire=ttl)
