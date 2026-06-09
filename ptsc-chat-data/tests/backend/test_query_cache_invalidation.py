import sys
from pathlib import Path

BACKEND_DIR = Path(__file__).resolve().parents[2] / "backend"
if str(BACKEND_DIR) not in sys.path:
    sys.path.insert(0, str(BACKEND_DIR))

from cache import bump_org_cache_version, get_cache_key
from request_context import RequestContext, request_context_scope


def test_query_cache_key_changes_when_dataset_version_changes() -> None:
    with request_context_scope(RequestContext(org_id="cache-org")):
        before = get_cache_key("Top khách hàng theo doanh thu", cache_meta={"dataset_version": "batch-a"})
        after = get_cache_key("Top khách hàng theo doanh thu", cache_meta={"dataset_version": "batch-b"})

    assert before != after


def test_query_cache_key_changes_after_org_cache_bump() -> None:
    with request_context_scope(RequestContext(org_id="cache-bump-org")):
        before = get_cache_key("Máy nào downtime nhiều nhất?")
        bump_org_cache_version("cache-bump-org")
        after = get_cache_key("Máy nào downtime nhiều nhất?")

    assert before != after
