"""Proof instrumentation counters for pitch/fundraising metrics.

Lightweight in-process counters. Can be exported to artifact_store
or a simple endpoint for board reporting.
"""

from __future__ import annotations

from collections import defaultdict
from threading import Lock

_lock = Lock()
_counters: dict[str, int] = defaultdict(int)


def increment(name: str, amount: int = 1) -> None:
    """Increment a counter by name."""
    with _lock:
        _counters[name] += amount


def get_all() -> dict[str, int]:
    """Return a snapshot of all counters."""
    with _lock:
        return dict(_counters)


def get(name: str) -> int:
    """Return a single counter value."""
    with _lock:
        return _counters.get(name, 0)


# Convenience functions for common events
def artifact_created(artifact_type: str) -> None:
    increment("artifacts_created")
    increment(f"artifacts_created_{artifact_type}")


def org_memory_approved() -> None:
    increment("org_memory_approved")


def data_issues_found(count: int) -> None:
    increment("data_issues_found", count)
