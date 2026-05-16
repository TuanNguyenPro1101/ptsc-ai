"""Redis-backed distributed rate limiter with in-memory fallback.

Used for:
  - Per-user/per-IP query rate limiting (replaces per-process deque in main.py)
  - Stripe webhook event idempotency (replaces in-memory set in billing_webhooks.py)

In PRODUCTION_MODE, REDIS_URL is always set (config.py validator enforces
CONVERSATION_STORE=redis which requires REDIS_URL). The in-memory fallback
exists for dev/test environments only.

SEC ref: SEC-7.1 (Redis rate limit), SEC-4.1 (Stripe webhook idempotency)
"""
from __future__ import annotations

import time
from collections import defaultdict, deque
from typing import Any

_fallback_buckets: dict[str, deque[float]] = defaultdict(deque)
_redis_client: Any | None = None
_redis_init_attempted = False


def _get_redis() -> Any | None:
    global _redis_client, _redis_init_attempted
    if _redis_init_attempted:
        return _redis_client
    _redis_init_attempted = True
    from config import settings
    url = str(settings.REDIS_URL or "").strip()
    if not url:
        return None
    try:
        import redis as _redis_lib
        _redis_client = _redis_lib.from_url(url, decode_responses=True, socket_timeout=0.5)
        _redis_client.ping()
    except Exception:
        _redis_client = None
    return _redis_client


def has_redis() -> bool:
    """Return True if Redis is reachable."""
    return _get_redis() is not None


def allow(key: str, max_requests: int, window_sec: int) -> bool:
    """Return True if the request is within the rate limit.

    Uses Redis INCR + EXPIRE sliding window counter when available.
    Falls back to per-process deque on Redis failure or when unavailable.

    Args:
        key: Namespaced key, e.g. "query:user:alice@example.com".
        max_requests: Maximum allowed requests in the window.
        window_sec: Window length in seconds.
    """
    r = _get_redis()
    if r is not None:
        try:
            redis_key = f"rl:{key}"
            count = r.incr(redis_key)
            if count == 1:
                r.expire(redis_key, window_sec)
            return count <= max_requests
        except Exception:
            pass  # fall through to in-memory on transient Redis failure

    # In-memory fallback (per-process — only safe for single-worker dev)
    now = time.time()
    bucket = _fallback_buckets[key]
    while bucket and (now - bucket[0]) > window_sec:
        bucket.popleft()
    if len(bucket) >= max_requests:
        return False
    bucket.append(now)
    return True


def is_duplicate_stripe_event(event_id: str) -> bool:
    """Return True if this Stripe event ID has already been processed.

    Uses Redis SET NX with 7-day TTL (Stripe retries within 3 days, so 7 days
    provides a comfortable safety margin). Returns False on Redis failure to
    avoid silent event drops (fail-open: prefer double-processing over silent drop).

    The in-memory fallback in billing_webhooks._processed_event_ids remains
    active for single-worker environments when Redis is unavailable.
    """
    r = _get_redis()
    if r is None:
        return False
    try:
        redis_key = f"stripe_event:{event_id}"
        # SET NX returns True if the key was newly set, None if it already existed
        was_new = r.set(redis_key, "1", nx=True, ex=7 * 24 * 3600)
        return was_new is None  # None → key existed → duplicate
    except Exception:
        return False  # fail open — prefer double-processing over silent drop
