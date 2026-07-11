import json
import sys
import time
from pathlib import Path

BACKEND_DIR = Path(__file__).resolve().parents[2] / "backend"
if str(BACKEND_DIR) not in sys.path:
    sys.path.insert(0, str(BACKEND_DIR))

from conversation_store import build_conversation_state_store
from config import Settings
from observability import (
    activate_trace,
    begin_trace,
    configure_trace_store,
    finalize_trace,
    get_recent_traces,
    record_llm_usage,
    reset_trace,
)


class FakeRedisClient:
    def __init__(self):
        self._data: dict[str, tuple[str, float | None]] = {}

    def _is_expired(self, key: str) -> bool:
        if key not in self._data:
            return True
        _value, expires_at = self._data[key]
        return expires_at is not None and time.time() >= expires_at

    def get(self, key: str):
        if self._is_expired(key):
            self._data.pop(key, None)
            return None
        return self._data[key][0]

    def set(self, key: str, value: str, ex: int | None = None):
        expires_at = time.time() + int(ex) if ex else None
        self._data[key] = (value, expires_at)

    def delete(self, key: str):
        self._data.pop(key, None)


def test_redis_conversation_state_store_roundtrip_with_fake_adapter() -> None:
    fake = FakeRedisClient()
    store = build_conversation_state_store(
        store_type="redis",
        redis_url="redis://unused-local",
        session_ttl_seconds=3600,
        redis_client=fake,
    )

    session_id = "phase2_state_roundtrip"
    store.record_turn(
        session_id=session_id,
        question="top 3 dự án theo lợi nhuận",
        sql="SELECT project_id, project_name FROM dim_project LIMIT 3",
        columns=["project_id", "project_name"],
        rows=[
            {"project_id": "P001", "project_name": "Project A"},
            {"project_id": "P002", "project_name": "Project B"},
            {"project_id": "P003", "project_name": "Project C"},
        ],
        planner={"intent": "project", "dimensions": ["project_name"]},
    )

    # New store instance should still resolve context from Redis-persisted state.
    store_rehydrated = build_conversation_state_store(
        store_type="redis",
        redis_url="redis://unused-local",
        session_ttl_seconds=3600,
        redis_client=fake,
    )

    context = store_rehydrated.get_followup_context(session_id, "các dự án này")
    assert context is not None
    assert context.get("focus_dimension") in {"project_id", "project_name"}
    assert isinstance(context.get("focus_values"), list)
    assert context.get("focus_values")


def test_redis_conversation_state_store_resolves_structured_clarification() -> None:
    fake = FakeRedisClient()
    store = build_conversation_state_store(
        store_type="redis",
        redis_url="redis://unused-local",
        session_ttl_seconds=3600,
        redis_client=fake,
    )

    session_id = "phase2_structured_clarify"
    store.record_turn(
        session_id=session_id,
        question="top 2 dự án",
        sql="SELECT project_id, project_name FROM dim_project LIMIT 2",
        columns=["project_id", "project_name"],
        rows=[
            {"project_id": "P001", "project_name": "Project A"},
            {"project_id": "P002", "project_name": "Project B"},
        ],
        planner={"intent": "project", "dimensions": ["project_name"]},
    )

    context = store.resolve_clarification_context(
        session_id,
        "doanh thu năm nay thế nào?",
        "turn_1.project",
    )

    assert context is not None
    assert context["ambiguity"]["requires_clarification"] is False
    assert context["focus_dimension"] == "project_id"
    assert context["focus_values"] == ["P001", "P002"]


def test_redis_conversation_state_store_persists_rag_turns() -> None:
    fake = FakeRedisClient()
    store = build_conversation_state_store(
        store_type="redis",
        redis_url="redis://unused-local",
        session_ttl_seconds=3600,
        redis_client=fake,
    )

    session_id = "phase2_rag_state"
    store.record_rag_turn(
        session_id=session_id,
        question="chi tiết báo giá",
        doc_ids=["doc_a", "doc_b", "doc_a"],
        chunk_ids=["chunk_1", "chunk_2", "chunk_1"],
    )

    store_rehydrated = build_conversation_state_store(
        store_type="redis",
        redis_url="redis://unused-local",
        session_ttl_seconds=3600,
        redis_client=fake,
    )

    assert store_rehydrated.get_last_rag_doc_ids(session_id) == ["doc_a", "doc_b"]
    assert store_rehydrated.get_last_rag_chunk_ids(session_id) == ["chunk_1", "chunk_2"]


def test_redis_conversation_state_store_has_history_roundtrip() -> None:
    """Fix 3 (chat-trust batch): has_history must round-trip through Redis the
    same way get_followup_context does — routers/query.py relies on it to tell
    a brand-new session apart from one with real (possibly reset) history."""
    fake = FakeRedisClient()
    store = build_conversation_state_store(
        store_type="redis",
        redis_url="redis://unused-local",
        session_ttl_seconds=3600,
        redis_client=fake,
    )

    assert store.has_history("phase2_has_history") is False

    store.record_turn(
        session_id="phase2_has_history",
        question="top 3 dự án theo lợi nhuận",
        sql="SELECT project_id FROM dim_project LIMIT 3",
        columns=["project_id"],
        rows=[{"project_id": "P001"}],
    )

    store_rehydrated = build_conversation_state_store(
        store_type="redis",
        redis_url="redis://unused-local",
        session_ttl_seconds=3600,
        redis_client=fake,
    )
    assert store_rehydrated.has_history("phase2_has_history") is True
    assert store_rehydrated.has_history("phase2_never_touched") is False


def test_redis_conversation_state_store_exposes_all_session_public_methods() -> None:
    from conversation_context import SessionContextStore
    from conversation_store import RedisConversationStateStore
    import inspect

    session_methods = {
        name
        for name, value in inspect.getmembers(SessionContextStore, predicate=inspect.isfunction)
        if not name.startswith("_")
    }
    redis_methods = {
        name
        for name, value in inspect.getmembers(RedisConversationStateStore, predicate=inspect.isfunction)
        if not name.startswith("_")
    }

    assert session_methods <= redis_methods


def test_redis_conversation_state_store_pop_scope_roundtrip() -> None:
    fake = FakeRedisClient()
    store = build_conversation_state_store(
        store_type="redis",
        redis_url="redis://unused-local",
        session_ttl_seconds=3600,
        redis_client=fake,
    )

    session_id = "phase2_pop_scope"
    store.record_turn(
        session_id=session_id,
        question="top 2 dự án",
        sql="SELECT project_id, project_name FROM dim_project LIMIT 2",
        columns=["project_id", "project_name"],
        rows=[
            {"project_id": "P001", "project_name": "Project A"},
            {"project_id": "P002", "project_name": "Project B"},
        ],
        planner={"intent": "project", "dimensions": ["project_name"]},
    )

    store_rehydrated = build_conversation_state_store(
        store_type="redis",
        redis_url="redis://unused-local",
        session_ttl_seconds=3600,
        redis_client=fake,
    )

    scope = store_rehydrated.pop_scope(session_id, "project")
    assert scope is not None
    assert scope["entity_type"] == "project"
    assert scope["scope_ids"] == ["P001", "P002"]


def test_redis_conversation_state_store_clear_session() -> None:
    fake = FakeRedisClient()
    store = build_conversation_state_store(
        store_type="redis",
        redis_url="redis://unused-local",
        session_ttl_seconds=3600,
        redis_client=fake,
    )

    session_id = "phase2_clear"
    store.record_turn(
        session_id=session_id,
        question="top khách hàng",
        sql="SELECT customer_id, customer_name FROM dim_customer",
        columns=["customer_id", "customer_name"],
        rows=[{"customer_id": "C001", "customer_name": "Customer A"}],
    )

    store.clear_session(session_id)
    assert store.get_followup_context(session_id, "các khách hàng này") is None


def test_build_redis_store_requires_redis_url() -> None:
    try:
        build_conversation_state_store(
            store_type="redis",
            redis_url="",
            session_ttl_seconds=3600,
        )
        assert False, "expected RuntimeError when redis_url is missing"
    except RuntimeError as exc:
        assert "REDIS_URL" in str(exc)


def test_trace_jsonl_store_persists_finalize_and_can_reload_after_reset(tmp_path: Path) -> None:
    trace_file = tmp_path / "trace_log.jsonl"

    configure_trace_store(store_type="jsonl", trace_log_file=str(trace_file))

    trace_id = begin_trace("phase2 observability", "s_phase2")
    token = activate_trace(trace_id)
    try:
        record_llm_usage(
            kind="sql",
            model="gpt-5.4-nano-2026-03-17",
            usage={"prompt_tokens": 60, "completion_tokens": 10, "total_tokens": 70},
            duration_ms=25,
        )
        finalize_trace(trace_id, total_latency_ms=120)
    finally:
        reset_trace(token)

    assert trace_file.exists()
    lines = [line for line in trace_file.read_text(encoding="utf-8").splitlines() if line.strip()]
    assert lines
    payload = json.loads(lines[-1])
    assert payload.get("trace_id") == trace_id

    # Simulate process memory reset by rebuilding trace store from persisted file.
    configure_trace_store(store_type="jsonl", trace_log_file=str(trace_file))
    recent = get_recent_traces(limit=5)
    assert any(str(item.get("trace_id", "")) == trace_id for item in recent)

    # Reset to default in-memory to avoid side effects on other tests.
    configure_trace_store(store_type="in_memory")


def test_settings_validate_runtime_fails_fast_for_redis_without_url() -> None:
    cfg = Settings(CONVERSATION_STORE="redis", REDIS_URL="")
    try:
        cfg.validate_runtime_settings()
        assert False, "expected ValueError when CONVERSATION_STORE=redis and REDIS_URL is empty"
    except ValueError as exc:
        assert "REDIS_URL" in str(exc)


def test_settings_validate_runtime_blocks_mcp_gateway_in_production() -> None:
    cfg = Settings(
        PRODUCTION_MODE=True,
        AUTH_ENABLED=True,
        RBAC_ENABLED=True,
        RATE_LIMIT_ENABLED=True,
        OPENAI_API_KEY="sk-test-key",
        APP_API_KEY="test-app-key",
        CONVERSATION_STORE="redis",
        REDIS_URL="redis://localhost:6379/0",
        TRACE_STORE="jsonl",
        AUTH_MODE="jwt",
        CORS_ORIGINS="https://orca.example.com",
        DB_PATH="/tmp/orca.db",
        MCP_GATEWAY_ENABLED=True,
    )
    try:
        cfg.validate_runtime_settings()
        assert False, "expected ValueError when MCP_GATEWAY_ENABLED=true in production"
    except ValueError as exc:
        assert "MCP_GATEWAY_ENABLED=false" in str(exc)


def test_settings_validate_runtime_requires_security_flags_in_production() -> None:
    required_flags = ("AUTH_ENABLED", "RBAC_ENABLED", "RATE_LIMIT_ENABLED")

    for missing_flag in required_flags:
        values = {flag: True for flag in required_flags}
        values[missing_flag] = False
        cfg = Settings(
            PRODUCTION_MODE=True,
            OPENAI_API_KEY="sk-test-key",
            APP_API_KEY="test-app-key",
            CONVERSATION_STORE="redis",
            REDIS_URL="redis://localhost:6379/0",
            TRACE_STORE="jsonl",
            AUTH_MODE="jwt",
            CORS_ORIGINS="https://orca.example.com",
            DB_PATH="/tmp/orca.db",
            **values,
        )

        try:
            cfg.validate_runtime_settings()
            assert False, f"expected ValueError when {missing_flag}=false in production"
        except ValueError as exc:
            assert f"PRODUCTION_MODE requires {missing_flag}=true" in str(exc)
