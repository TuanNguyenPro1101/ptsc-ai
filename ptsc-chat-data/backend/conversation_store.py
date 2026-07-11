from __future__ import annotations

import json
import time
from collections import deque
from typing import Any, Protocol

from conversation_context import SessionContextStore


class ConversationStateStore(Protocol):
    def get_followup_context(
        self,
        session_id: str,
        question: str,
        current_dataset_version: str | None = None,
    ) -> dict[str, Any] | None:
        ...

    def has_history(self, session_id: str) -> bool:
        ...

    def resolve_clarification_context(
        self,
        session_id: str,
        question: str,
        entity_set_id: str,
        current_dataset_version: str | None = None,
    ) -> dict[str, Any] | None:
        ...

    def pop_scope(self, session_id: str, entity_type: str | None = None) -> dict[str, Any] | None:
        ...

    def record_turn(
        self,
        session_id: str,
        question: str,
        sql: str,
        columns: list[str],
        rows: list[dict[str, Any]],
        resolved_reference: dict[str, Any] | None = None,
        planner: dict[str, Any] | None = None,
        dataset_version: str = "",
    ) -> None:
        ...

    def record_rag_turn(
        self,
        *,
        session_id: str,
        question: str,
        doc_ids: list[str],
        chunk_ids: list[str],
    ) -> None:
        ...

    def get_last_rag_doc_ids(self, session_id: str) -> list[str]:
        ...

    def get_last_rag_chunk_ids(self, session_id: str) -> list[str]:
        ...

    def consume_pending_notice(self, session_id: str) -> str | None:
        ...

    def clear_session(self, session_id: str) -> None:
        ...

    def evict_expired(self) -> None:
        ...


class InMemoryConversationStateStore(SessionContextStore):
    """Default local/dev implementation backed by process memory."""


class _RedisClientProtocol(Protocol):
    def get(self, key: str):
        ...

    def set(self, key: str, value: str, ex: int | None = None):
        ...

    def delete(self, key: str):
        ...


class RedisConversationStateStore:
    """Persist per-session conversation state in Redis.

    Notes:
    - This implementation keeps follow-up logic unchanged by reusing SessionContextStore internals.
    - On each operation we hydrate only the requested session into an in-memory store, run logic,
      then serialize that session back to Redis with TTL.
    """

    def __init__(
        self,
        *,
        redis_url: str,
        session_ttl_seconds: int,
        max_turns: int = 6,
        max_rows: int = 100,
        max_values: int = 8,
        max_sessions: int = 500,
        clarify_confidence_threshold: float = 0.88,
        clarify_confidence_gap_threshold: float = 0.12,
        redis_client: _RedisClientProtocol | None = None,
    ):
        self._redis = redis_client or self._build_redis_client(redis_url)
        self._ttl = max(60, int(session_ttl_seconds))
        self._key_prefix = "conversation_state:"
        self._store = SessionContextStore(
            max_turns=max_turns,
            max_rows=max_rows,
            max_values=max_values,
            max_sessions=max_sessions,
            session_ttl_seconds=session_ttl_seconds,
            clarify_confidence_threshold=clarify_confidence_threshold,
            clarify_confidence_gap_threshold=clarify_confidence_gap_threshold,
        )

    @staticmethod
    def _build_redis_client(redis_url: str):
        try:
            import redis
        except Exception as exc:  # pragma: no cover - covered via injected fake in tests
            raise RuntimeError(
                "CONVERSATION_STORE=redis requires redis package. Install with: pip install redis"
            ) from exc

        return redis.Redis.from_url(redis_url, decode_responses=True)

    def _key(self, session_id: str) -> str:
        return f"{self._key_prefix}{session_id}"

    @staticmethod
    def _serialize_turns(turns: deque[dict[str, Any]] | list[dict[str, Any]]) -> list[dict[str, Any]]:
        return [dict(item) for item in list(turns)]

    def _export_session_state(self, session_id: str) -> dict[str, Any]:
        history = self._store._history.get(session_id, deque())
        payload: dict[str, Any] = {
            "history": self._serialize_turns(history),
            "turn_counter": int(self._store._turn_counters.get(session_id, 0)),
            "active_focus_stack": list(self._store._active_focus_stack.get(session_id, [])),
            "scope_stack": list(self._store._scope_stack.get(session_id, [])),
            "root_anchor": dict(self._store._root_anchor.get(session_id, {})),
            "current_focus": dict(self._store._current_focus.get(session_id, {})),
            "rag_state": dict(self._store._rag_state.get(session_id, {})),
            "last_access": float(self._store._last_access.get(session_id, time.time())),
        }
        return payload

    def _import_session_state(self, session_id: str, payload: dict[str, Any]) -> None:
        # Ensure a template deque exists to preserve configured maxlen.
        template_history = self._store._history[session_id]
        maxlen = template_history.maxlen

        turns = payload.get("history") or []
        if not isinstance(turns, list):
            turns = []
        self._store._history[session_id] = deque(turns, maxlen=maxlen)

        self._store._turn_counters[session_id] = int(payload.get("turn_counter", 0) or 0)

        active_focus_stack = payload.get("active_focus_stack") or []
        scope_stack = payload.get("scope_stack") or []
        self._store._active_focus_stack[session_id] = list(active_focus_stack) if isinstance(active_focus_stack, list) else []
        self._store._scope_stack[session_id] = list(scope_stack) if isinstance(scope_stack, list) else []

        root_anchor = payload.get("root_anchor") or {}
        current_focus = payload.get("current_focus") or {}
        rag_state = payload.get("rag_state") or {}
        self._store._root_anchor[session_id] = dict(root_anchor) if isinstance(root_anchor, dict) else {}
        self._store._current_focus[session_id] = dict(current_focus) if isinstance(current_focus, dict) else {}
        self._store._rag_state[session_id] = dict(rag_state) if isinstance(rag_state, dict) else {}

        self._store._last_access[session_id] = float(payload.get("last_access", time.time()) or time.time())

    def _load_session(self, session_id: str) -> None:
        raw = self._redis.get(self._key(session_id))
        if not raw:
            self._store.clear_session(session_id)
            return

        try:
            payload = json.loads(raw)
        except Exception:
            self._store.clear_session(session_id)
            return

        if not isinstance(payload, dict):
            self._store.clear_session(session_id)
            return

        self._import_session_state(session_id, payload)

    def _save_session(self, session_id: str) -> None:
        payload = self._export_session_state(session_id)
        serialized = json.dumps(payload, ensure_ascii=False, separators=(",", ":"))
        self._redis.set(self._key(session_id), serialized, ex=self._ttl)

    def get_followup_context(
        self,
        session_id: str,
        question: str,
        current_dataset_version: str | None = None,
    ) -> dict[str, Any] | None:
        if not session_id:
            return None
        self._load_session(session_id)
        context = self._store.get_followup_context(
            session_id,
            question,
            current_dataset_version=current_dataset_version,
        )
        self._save_session(session_id)
        return context

    def has_history(self, session_id: str) -> bool:
        if not session_id:
            return False
        self._load_session(session_id)
        value = self._store.has_history(session_id)
        self._save_session(session_id)
        return value

    def resolve_clarification_context(
        self,
        session_id: str,
        question: str,
        entity_set_id: str,
        current_dataset_version: str | None = None,
    ) -> dict[str, Any] | None:
        if not session_id:
            return None
        self._load_session(session_id)
        context = self._store.resolve_clarification_context(
            session_id,
            question,
            entity_set_id,
            current_dataset_version=current_dataset_version,
        )
        self._save_session(session_id)
        return context

    def pop_scope(self, session_id: str, entity_type: str | None = None) -> dict[str, Any] | None:
        if not session_id:
            return None
        self._load_session(session_id)
        scope = self._store.pop_scope(session_id, entity_type)
        self._save_session(session_id)
        return scope

    def record_turn(
        self,
        session_id: str,
        question: str,
        sql: str,
        columns: list[str],
        rows: list[dict[str, Any]],
        resolved_reference: dict[str, Any] | None = None,
        planner: dict[str, Any] | None = None,
        dataset_version: str = "",
    ) -> None:
        if not session_id:
            return
        self._load_session(session_id)
        self._store.record_turn(
            session_id=session_id,
            question=question,
            sql=sql,
            columns=columns,
            rows=rows,
            resolved_reference=resolved_reference,
            planner=planner,
            dataset_version=dataset_version,
        )
        self._save_session(session_id)

    def record_rag_turn(
        self,
        *,
        session_id: str,
        question: str,
        doc_ids: list[str],
        chunk_ids: list[str],
    ) -> None:
        if not session_id:
            return
        self._load_session(session_id)
        self._store.record_rag_turn(
            session_id=session_id,
            question=question,
            doc_ids=doc_ids,
            chunk_ids=chunk_ids,
        )
        self._save_session(session_id)

    def get_last_rag_doc_ids(self, session_id: str) -> list[str]:
        if not session_id:
            return []
        self._load_session(session_id)
        values = self._store.get_last_rag_doc_ids(session_id)
        self._save_session(session_id)
        return values

    def get_last_rag_chunk_ids(self, session_id: str) -> list[str]:
        if not session_id:
            return []
        self._load_session(session_id)
        values = self._store.get_last_rag_chunk_ids(session_id)
        self._save_session(session_id)
        return values

    def consume_pending_notice(self, session_id: str) -> str | None:
        if not session_id:
            return None
        self._load_session(session_id)
        notice = self._store.consume_pending_notice(session_id)
        self._save_session(session_id)
        return notice

    def clear_session(self, session_id: str) -> None:
        if not session_id:
            return
        self._store.clear_session(session_id)
        self._redis.delete(self._key(session_id))

    def evict_expired(self) -> None:
        # Redis key TTL handles expiry server-side.
        return


def build_conversation_state_store(
    *,
    store_type: str,
    session_ttl_seconds: int,
    redis_url: str = "",
    max_turns: int = 6,
    max_rows: int = 100,
    max_values: int = 8,
    max_sessions: int = 500,
    clarify_confidence_threshold: float = 0.88,
    clarify_confidence_gap_threshold: float = 0.12,
    redis_client: _RedisClientProtocol | None = None,
) -> ConversationStateStore:
    normalized = str(store_type or "").strip().lower() or "in_memory"
    if normalized == "in_memory":
        return InMemoryConversationStateStore(
            max_turns=max_turns,
            max_rows=max_rows,
            max_values=max_values,
            max_sessions=max_sessions,
            session_ttl_seconds=session_ttl_seconds,
            clarify_confidence_threshold=clarify_confidence_threshold,
            clarify_confidence_gap_threshold=clarify_confidence_gap_threshold,
        )

    if normalized == "redis":
        if not str(redis_url or "").strip():
            raise RuntimeError("CONVERSATION_STORE=redis requires REDIS_URL to be set")
        return RedisConversationStateStore(
            redis_url=redis_url,
            session_ttl_seconds=session_ttl_seconds,
            max_turns=max_turns,
            max_rows=max_rows,
            max_values=max_values,
            max_sessions=max_sessions,
            clarify_confidence_threshold=clarify_confidence_threshold,
            clarify_confidence_gap_threshold=clarify_confidence_gap_threshold,
            redis_client=redis_client,
        )

    raise RuntimeError("CONVERSATION_STORE must be one of: in_memory, redis")
