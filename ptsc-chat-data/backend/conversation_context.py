from collections import defaultdict, deque
from typing import Any
import re
import time

from metadata_registry import REGISTRY


FOLLOWUP_MARKERS = re.compile(
    r"((các|những|nhóm|list|danh\s*sách).*(này|trên|đó|kể\s*trên|vừa\s*(nêu|nói|nhắc|liệt\s*kê)|đang\s*(nhắc\s*tới|đề\s*cập)))|"
    r"(như\s*(trên|đã\s*(nêu|nói|liệt\s*kê))|trong\s*số\s*này|ở\s*(trên|câu\s*trước)|trước\s*đó|phía\s*trên|nói\s*trên|vừa\s*(phân\s*tích|hỏi)|đề\s*cập\s*ở\s*trên|"
    r"mentioned\s*above|same\s*as\s*above|same\s*group|these|those)",
    flags=re.IGNORECASE,
)

REFINEMENT_MARKERS = re.compile(
    r"(top\s*\d+|lấy\s*(top\s*)?\d+|limit\s*\d+|chỉ\s*(lấy\s*)?top\s*\d+|"
    r"chỉ\s*lấy\s*\d+|giảm\s*còn\s*\d+|rút\s*gọn\s*còn\s*\d+|"
    r"chỉ\s*tính\s*trong\s*(năm|nam|quý|quy|tháng|thang)\s*(gần\s*nhất|gan\s*nhat|mới\s*nhất|moi\s*nhat)|"
    r"(năm|nam|quý|quy|tháng|thang)\s*(gần\s*nhất|gan\s*nhat|mới\s*nhất|moi\s*nhat)|"
    r"trong\s*(năm|nam|quý|quy|tháng|thang)\s*(gần\s*nhất|gan\s*nhat|mới\s*nhất|moi\s*nhat)|"
    r"(năm|nam|quý|quy|tháng|thang)\s*nay|hiện\s*tại|mới\s*nhất|"
    r"latest\s*(year|quarter|month)|current\s*(year|quarter|month)|"
    r"just\s*top\s*\d+|only\s*top\s*\d+|only\s*\d+|"
    r"top\s*\d+\s*(thôi|nha|nhé)|lấy\s*top\s*\d+\s*thôi|"
    r"còn\s+(xét\s+)?theo|còn\s+về|thì\s+sao|thi\s+sao)",
    flags=re.IGNORECASE,
)

# Template-scoped refinement phrasings. The shared markers above cover top-N and
# time narrowing; PMO users refine by task CATEGORY instead ("chỉ tính nhiệm vụ
# trọng tâm thôi"), which otherwise drops the conversation context entirely and
# hands the turn to the LLM planner.
TEMPLATE_REFINEMENT_MARKERS: dict[str, re.Pattern[str]] = {
    "pmo_task_tracking": re.compile(
        r"ch[ỉi]\s*(t[íi]nh|l[ấa]y|xem|l[ọo]c|gi[ữu])|"
        r"l[ọo]c\s*(l[ạa]i|theo|ri[êe]ng)|"
        r"b[ỏo]\s*(qua|c[áa]c)\s*",
        flags=re.IGNORECASE,
    ),
}

TOPIC_RESET_MARKERS = re.compile(
    r"(bỏ\s*qua\s*nhóm\s*trên|xem\s*toàn\s*bộ|toàn\s*bộ\s*dữ\s*liệu|all\s*data|ignore\s*previous\s*scope)",
    flags=re.IGNORECASE,
)

# Pronoun / group back-references to the previous result. FOLLOWUP_MARKERS only
# catches the noun-phrase form ("nhóm … đó"); this also catches bare pronouns
# ("của họ", "của nó") so a metric refinement on the prior entity-set keeps scope.
BACKREF_MARKERS = re.compile(
    r"(của\s*(họ|nó|chúng)|chúng\s*nó|tụi\s*nó|nhóm\s*(đó|này|trên|kia)|"
    r"của\s*(các|những)\s*\w+\s*(đó|này|trên))",
    flags=re.IGNORECASE,
)

SCOPE_BACKTRACK_MARKERS = re.compile(
    r"(quay\s*lại|trở\s*lại|trở\s*về|xem\s*lại|back\s*to|"
    r"như\s*câu\s*trước|nhóm\s*cũ|danh\s*sách\s*trước|"
    r"nhóm\s*vừa\s*rồi|vừa\s*rồi|ban\s*đầu|initial\s*group|original\s*group)",
    flags=re.IGNORECASE,
)


class SessionContextStore:
    def __init__(
        self,
        max_turns: int = 6,
        max_rows: int = 100,
        max_values: int = 8,
        max_sessions: int = 500,
        session_ttl_seconds: int = 7200,
        clarify_confidence_threshold: float = 0.88,
        clarify_confidence_gap_threshold: float = 0.12,
    ):
        self._history: dict[str, deque[dict[str, Any]]] = defaultdict(lambda: deque(maxlen=max_turns))
        self._turn_counters: dict[str, int] = defaultdict(int)
        self._active_focus_stack: dict[str, list[dict[str, Any]]] = defaultdict(list)
        self._scope_stack: dict[str, list[dict[str, Any]]] = defaultdict(list)
        self._root_anchor: dict[str, dict[str, Any]] = {}
        self._current_focus: dict[str, dict[str, Any]] = {}
        self._last_access: dict[str, float] = {}
        # B3: per-session RAG breadcrumb (doc/chunk IDs only — no raw content,
        # CTO-compliant). Used to bias follow-up RAG queries toward the
        # documents the user already saw.
        self._rag_state: dict[str, dict[str, list[str]]] = {}
        self._pending_notices: dict[str, str] = {}
        self._max_rows = max_rows
        self._max_values = max_values
        self._max_sessions = max(1, int(max_sessions))
        self._session_ttl_seconds = max(60, int(session_ttl_seconds))
        self._clarify_confidence_threshold = max(0.0, min(1.0, float(clarify_confidence_threshold)))
        self._clarify_confidence_gap_threshold = max(0.0, min(1.0, float(clarify_confidence_gap_threshold)))

    ENTITY_CONFIG: dict[str, dict[str, list[str] | str]] = {
        spec.entity_type: {
            "name_fields": [spec.label_field],
            "id_fields": [spec.id_field],
            "fallback_key": spec.label_field,
        }
        for spec in REGISTRY.entities
    }

    DIMENSION_TO_ENTITY_TYPE = dict(REGISTRY.dimension_to_entity_type)

    ENTITY_GRAPH: dict[tuple[str, str], dict[str, Any]] = {}
    for _src in REGISTRY.entities:
        for _dst in REGISTRY.entities:
            if _src.entity_type == _dst.entity_type:
                continue
            _path = REGISTRY.relationship_graph.find_path(_src.table, _dst.table)
            if not _path:
                continue
            _entity_path = [
                REGISTRY.entity_by_table[table_name].entity_type
                for table_name in _path.tables
                if table_name in REGISTRY.entity_by_table
            ]
            ENTITY_GRAPH[(_src.entity_type, _dst.entity_type)] = {
                "relationship_path": _entity_path,
                "must_preserve_source_columns": [_src.label_field],
            }

    SOURCE_ENTITY_PATTERN = dict(REGISTRY.source_patterns)

    TARGET_ENTITY_PATTERN = dict(REGISTRY.target_patterns)

    @staticmethod
    def _looks_like_followup(question: str) -> bool:
        return bool(FOLLOWUP_MARKERS.search(question.strip().lower()))

    @staticmethod
    def _looks_like_refinement_followup(question: str) -> bool:
        text = question.strip().lower()
        if REFINEMENT_MARKERS.search(text):
            return True
        from metric_registry import get_current_org_template

        extra = TEMPLATE_REFINEMENT_MARKERS.get(get_current_org_template() or "")
        return bool(extra and extra.search(text))

    @staticmethod
    def _normalize_detail_level(value: str | None) -> str:
        normalized = str(value or "").strip().lower()
        return "detail" if normalized == "detail" else "summary"

    @staticmethod
    def _is_topic_reset(question: str) -> bool:
        return bool(TOPIC_RESET_MARKERS.search((question or "").strip()))

    def _is_kpi_topic_switch(self, question: str, previous_planner: dict[str, Any]) -> bool:
        """True when a follow-up names a metric/KPI orthogonal to the previous
        turn's plan — e.g. "OEE theo ngày trong tháng gần nhất" after
        "Top khách hàng theo doanh thu".

        The explicit TOPIC_RESET_MARKERS (and the entity-mismatch branch below)
        don't catch this *implicit* switch — OEE is a metric, not an entity — so
        the prior customer scope is inherited into an OEE plan, producing a mixed
        ``customer:trend:oee`` profile that demands ``dim_customer`` and fails
        (prod QA M2). Conservative by construction: a genuine back-reference
        follow-up ("…của họ") keeps scope; fires only when the follow-up's KPI
        set is WHOLLY disjoint from the previous plan's. Template-aware (mirrors
        planner_intent.detect_kpis). Fail-open → False."""
        prev_kpis = {str(k) for k in (previous_planner.get("kpis") or [])}
        if not prev_kpis:
            return False
        if self._looks_like_followup(question):
            return False
        # A pronoun/group back-reference to the previous result ("…của họ",
        # "của nó", "nhóm đó/trên") legitimately keeps scope even with a new
        # metric (FOLLOWUP_MARKERS only catches the "nhóm … đó" noun-phrase form).
        if BACKREF_MARKERS.search(question.strip().lower()):
            return False
        try:
            from metric_registry import get_current_org_template
            from planner_intent import KPI_KEYWORDS, TEMPLATE_KPI_KEYWORDS
            from planner_text import match_text

            text = match_text(question)
            mentioned = {name for name, pat in KPI_KEYWORDS.items() if pat.search(text)}
            for name, pat in TEMPLATE_KPI_KEYWORDS.get(get_current_org_template(), []):
                if pat.search(text):
                    mentioned.add(name)
        except Exception:
            return False
        if not mentioned:
            return False
        return mentioned.isdisjoint(prev_kpis)

    @staticmethod
    def _looks_like_scope_backtrack(question: str) -> bool:
        return bool(SCOPE_BACKTRACK_MARKERS.search((question or "").strip()))

    def _drop_session(self, session_id: str) -> None:
        self._history.pop(session_id, None)
        self._turn_counters.pop(session_id, None)
        self._active_focus_stack.pop(session_id, None)
        self._scope_stack.pop(session_id, None)
        self._root_anchor.pop(session_id, None)
        self._current_focus.pop(session_id, None)
        self._rag_state.pop(session_id, None)
        self._pending_notices.pop(session_id, None)
        self._last_access.pop(session_id, None)

    def _touch_session(self, session_id: str) -> None:
        self._last_access[session_id] = time.time()

    def _evict_expired_sessions(self) -> None:
        now = time.time()
        expired = [
            session_id
            for session_id, last_access in self._last_access.items()
            if now - last_access > self._session_ttl_seconds
        ]
        for session_id in expired:
            self._drop_session(session_id)

    def _evict_if_oversize(self) -> None:
        while len(self._last_access) > self._max_sessions:
            evict_id = min(self._last_access.items(), key=lambda item: item[1])[0]
            self._drop_session(evict_id)

    def _prepare_session_access(self, session_id: str) -> None:
        self._evict_expired_sessions()
        self._touch_session(session_id)
        self._evict_if_oversize()

    def clear_session(self, session_id: str) -> None:
        self._drop_session(session_id)

    def evict_expired(self) -> None:
        self._evict_expired_sessions()

    def _push_scope(self, session_id: str, scope: dict[str, Any]) -> None:
        if not isinstance(scope, dict) or not scope:
            return
        self._scope_stack[session_id].append(dict(scope))
        max_scopes = max(6, self._history[session_id].maxlen * 4)
        if len(self._scope_stack[session_id]) > max_scopes:
            self._scope_stack[session_id] = self._scope_stack[session_id][-max_scopes:]

    def pop_scope(self, session_id: str, entity_type: str | None = None) -> dict[str, Any] | None:
        stack = self._scope_stack.get(session_id, [])
        if not stack:
            return None

        if entity_type:
            normalized = str(entity_type).strip().lower()
            for idx in range(len(stack) - 1, -1, -1):
                scope = stack[idx]
                if str(scope.get("entity_type", "")).strip().lower() == normalized:
                    picked = dict(scope)
                    self._scope_stack[session_id] = stack[: idx + 1]
                    self._current_focus[session_id] = picked
                    return picked
            return None

        picked = dict(stack[-1])
        self._scope_stack[session_id] = stack[:-1] if len(stack) > 1 else stack
        self._current_focus[session_id] = picked
        return picked

    def _resolve_scope_backtrack(self, session_id: str, history: deque[dict[str, Any]], question: str) -> dict[str, Any] | None:
        stack = self._scope_stack.get(session_id, [])
        if not stack:
            return None

        q = (question or "").strip().lower()
        if re.search(r"(ban\s*đầu|ban\s*dau|original|initial)", q, flags=re.IGNORECASE):
            root_scope = self._resolve_session_scope(session_id, history, self._root_anchor.get(session_id))
            if root_scope:
                return root_scope

        target_type = self._detect_target_entity_type(question)
        if target_type:
            for scope in reversed(stack):
                if str(scope.get("entity_type", "")).strip().lower() == target_type:
                    return dict(scope)

        return dict(stack[-1])

    @staticmethod
    def _select_focus_dimension(columns: list[str], rows: list[dict[str, Any]]) -> str | None:
        preferred = tuple(
            list(dict.fromkeys([spec.label_field for spec in REGISTRY.entities]))
            + ["business_unit"]
        )
        for col in preferred:
            if col in columns and any(isinstance(row.get(col), str) for row in rows):
                return col
        return None

    def _extract_focus_values(self, rows: list[dict[str, Any]], column: str) -> list[str]:
        values: list[str] = []
        seen: set[str] = set()
        for row in rows:
            value = row.get(column)
            if not isinstance(value, str):
                continue
            cleaned = value.strip()
            if not cleaned:
                continue
            lowered = cleaned.lower()
            if lowered in seen:
                continue
            seen.add(lowered)
            values.append(cleaned)
            if len(values) >= self._max_values:
                break
        return values

    @staticmethod
    def _extract_rank_context(question: str) -> str:
        text = (question or "").strip()
        if len(text) > 120:
            return text[:117] + "..."
        return text

    @staticmethod
    def _dedupe_values(items: list[Any], max_values: int | None = None) -> list[str]:
        out: list[str] = []
        seen: set[str] = set()
        for item in items:
            normalized = str(item).strip()
            if not normalized:
                continue
            lowered = normalized.lower()
            if lowered in seen:
                continue
            seen.add(lowered)
            out.append(normalized)
            if isinstance(max_values, int) and max_values > 0 and len(out) >= max_values:
                break
        return out

    def _build_entity_sets(
        self,
        turn_id: str,
        question: str,
        columns: list[str],
        rows: list[dict[str, Any]],
        resolved_reference: dict[str, Any] | None = None,
    ) -> list[dict[str, Any]]:
        entity_sets: list[dict[str, Any]] = []

        for entity_type, config in self.ENTITY_CONFIG.items():
            name_fields = [str(v).lower() for v in config.get("name_fields", [])]
            id_fields = [str(v).lower() for v in config.get("id_fields", [])]
            fallback_key = str(config.get("fallback_key", ""))

            detected_name_field = ""
            detected_id_field = ""

            names: list[Any] = []
            ids: list[Any] = []
            for row in rows[: self._max_rows]:
                normalized_row = {str(k).strip().lower(): v for k, v in row.items()}
                if not detected_name_field:
                    detected_name_field = next((field for field in name_fields if field in normalized_row), "")
                if not detected_id_field:
                    detected_id_field = next((field for field in id_fields if field in normalized_row), "")
                if detected_name_field:
                    names.append(normalized_row.get(detected_name_field))
                if detected_id_field:
                    ids.append(normalized_row.get(detected_id_field))

            # Full scope values are used to filter follow-up SQL; preview values are for UI/prompt brevity.
            scope_values = self._dedupe_values(names)
            scope_ids = self._dedupe_values(ids)
            preview_values = self._dedupe_values(scope_values, self._max_values)
            preview_ids = self._dedupe_values(scope_ids, self._max_values)
            if not scope_values and not scope_ids:
                continue

            key_field = detected_id_field if scope_ids else (detected_name_field or fallback_key)
            entity_set = {
                "entity_set_id": f"{turn_id}.{entity_type}",
                "entity_type": entity_type,
                "key_field": key_field,
                "value_field": detected_name_field or fallback_key,
                "values": preview_values,
                "ids": preview_ids,
                "scope_values": scope_values,
                "scope_ids": scope_ids,
                "source_turn_id": turn_id,
                "source_question": question,
                "rank_context": self._extract_rank_context(question),
            }

            if resolved_reference:
                source_type = str(resolved_reference.get("source_entity_type", "")).strip().lower()
                source_turn = str(resolved_reference.get("source_turn_id", "")).strip()
                if source_type and source_turn and source_type != entity_type:
                    entity_set["derived_from"] = {
                        "entity_type": source_type,
                        "source_turn_id": source_turn,
                    }

            entity_sets.append(entity_set)

        return entity_sets

    def _scope_from_entity_set(self, entity_set: dict[str, Any]) -> dict[str, Any]:
        scope_values = entity_set.get("scope_values") or []
        scope_ids = entity_set.get("scope_ids") or []
        values = entity_set.get("values") or []
        ids = entity_set.get("ids") or []

        return {
            "entity_type": str(entity_set.get("entity_type", "")).strip().lower(),
            "entity_set_id": str(entity_set.get("entity_set_id", "")).strip(),
            "key_field": str(entity_set.get("key_field", "")).strip().lower(),
            "value_field": str(entity_set.get("value_field", "")).strip().lower(),
            "source_turn_id": str(entity_set.get("source_turn_id", "")).strip(),
            "source_question": str(entity_set.get("source_question", "")).strip(),
            "count": len(scope_ids) if isinstance(scope_ids, list) and scope_ids else len(scope_values),
            "preview": ids if isinstance(ids, list) and ids else (values if isinstance(values, list) else []),
            "scope_values": scope_values if isinstance(scope_values, list) else [],
            "scope_ids": scope_ids if isinstance(scope_ids, list) else [],
        }

    def _resolve_session_scope(self, session_id: str, history: deque[dict[str, Any]], scope_ref: dict[str, Any] | None) -> dict[str, Any] | None:
        if not isinstance(scope_ref, dict) or not scope_ref:
            return None

        entity_set_id = str(scope_ref.get("entity_set_id", "")).strip()
        if entity_set_id:
            entity_set = self._find_entity_set_by_id(history, entity_set_id)
            if entity_set:
                return self._scope_from_entity_set(entity_set)

        entity_type = str(scope_ref.get("entity_type", "")).strip().lower()
        if entity_type:
            latest = self._find_latest_entity_set(history, entity_type)
            if latest:
                return self._scope_from_entity_set(latest)

        current_scope = self._current_focus.get(session_id)
        if isinstance(current_scope, dict) and current_scope:
            return dict(current_scope)
        return None

    def _find_latest_entity_set(self, history: deque[dict[str, Any]], entity_type: str) -> dict[str, Any] | None:
        for turn in reversed(history):
            for entity_set in reversed(turn.get("entity_sets", [])):
                if entity_set.get("entity_type") == entity_type:
                    return entity_set
        return None

    def _find_entity_set_by_id(self, history: deque[dict[str, Any]], entity_set_id: str) -> dict[str, Any] | None:
        lookup = (entity_set_id or "").strip()
        if not lookup:
            return None
        for turn in reversed(history):
            for entity_set in turn.get("entity_sets", []):
                if entity_set.get("entity_set_id") == lookup:
                    return entity_set
        return None

    def _list_recent_focus_candidates(self, history: deque[dict[str, Any]], session_id: str) -> list[dict[str, Any]]:
        candidates: list[dict[str, Any]] = []
        seen_types: set[str] = set()

        current_scope = self._current_focus.get(session_id)
        if isinstance(current_scope, dict) and current_scope:
            current_set_id = str(current_scope.get("entity_set_id", "")).strip()
            current_set = self._find_entity_set_by_id(history, current_set_id)
            if current_set:
                current_type = str(current_set.get("entity_type", "")).strip().lower()
                if current_type:
                    candidates.append(current_set)
                    seen_types.add(current_type)

        focus_stack = self._active_focus_stack.get(session_id, [])
        for item in reversed(focus_stack):
            entity_type = str(item.get("entity_type", "")).strip().lower()
            entity_set_id = str(item.get("entity_set_id", "")).strip()
            if not entity_type or not entity_set_id or entity_type in seen_types:
                continue
            entity_set = self._find_entity_set_by_id(history, entity_set_id)
            if not entity_set:
                continue
            candidates.append(entity_set)
            seen_types.add(entity_type)
        return candidates

    def _choose_source_from_candidates(
        self,
        candidates: list[dict[str, Any]],
        source_hint: str | None,
        target_entity_type: str | None,
    ) -> tuple[dict[str, Any] | None, dict[str, Any] | None]:
        if not candidates:
            return None, None

        normalized_source_hint = (source_hint or "").strip().lower()
        normalized_target = (target_entity_type or "").strip().lower()

        if normalized_source_hint and normalized_source_hint != "generic":
            picked = next((c for c in candidates if str(c.get("entity_type", "")).strip().lower() == normalized_source_hint), None)
            if picked:
                return picked, {
                    "is_ambiguous": False,
                    "requires_clarification": False,
                    "confidence": 0.98,
                    "reason": "explicit_source_mention",
                    "candidates": [
                        {
                            "entity_type": str(picked.get("entity_type", "")),
                            "entity_set_id": str(picked.get("entity_set_id", "")),
                            "confidence": 0.98,
                        }
                    ],
                }
            # The user explicitly named an entity type that is not in the recent focus candidates
            # (e.g., Q13 returned project-level rows so "contract" was never stored as a scope).
            # Do NOT ask for clarification — trust the explicit mention and let the LLM proceed.
            return None, {
                "is_ambiguous": False,
                "requires_clarification": False,
                "confidence": 0.9,
                "reason": "explicit_source_no_candidate",
                "candidates": [],
            }

        scored: list[tuple[float, dict[str, Any]]] = []
        for index, candidate in enumerate(candidates):
            entity_type = str(candidate.get("entity_type", "")).strip().lower()
            recency_score = max(0.0, 1.0 - index * 0.25)
            compatibility = 0.2 if normalized_target and (entity_type, normalized_target) in self.ENTITY_GRAPH else 0.0
            base = 0.6 if normalized_source_hint == "generic" else 0.7
            confidence = min(0.99, base + recency_score * 0.2 + compatibility)
            scored.append((confidence, candidate))

        scored.sort(key=lambda x: x[0], reverse=True)
        top_confidence, top_candidate = scored[0]
        second_confidence = scored[1][0] if len(scored) > 1 else 0.0
        confidence_gap = top_confidence - second_confidence
        # Policy: ask clarification when confidence is low OR top-two candidates are too close.
        needs_clarification = len(scored) > 1 and (
            top_confidence < self._clarify_confidence_threshold
            or confidence_gap < self._clarify_confidence_gap_threshold
        )

        ambiguity_info = {
            "is_ambiguous": len(scored) > 1,
            "requires_clarification": needs_clarification,
            "confidence": round(top_confidence, 3),
            "confidence_gap": round(confidence_gap, 3),
            "clarify_threshold": round(self._clarify_confidence_threshold, 3),
            "clarify_gap_threshold": round(self._clarify_confidence_gap_threshold, 3),
            "reason": "generic_reference_multi_focus" if normalized_source_hint == "generic" else "implicit_reference",
            "candidates": [
                {
                    "entity_type": str(candidate.get("entity_type", "")),
                    "entity_set_id": str(candidate.get("entity_set_id", "")),
                    "confidence": round(confidence, 3),
                    "preview": [
                        str(value)
                        for value in (candidate.get("values") or candidate.get("ids") or [])[: self._max_values]
                    ],
                }
                for confidence, candidate in scored[:3]
            ],
        }

        return top_candidate, ambiguity_info

    def has_history(self, session_id: str) -> bool:
        """True when this session has at least one recorded turn.

        Used by routers/query.py to tell "brand new session" apart from the
        several OTHER reasons get_followup_context can return None (topic
        reset, dataset-version change, the KPI-topic-switch guard) — those all
        require history to already exist, so they must not be treated as an
        empty session (chat-trust Fix 3)."""
        sid = str(session_id or "").strip()
        if not sid:
            return False
        self._prepare_session_access(sid)
        return bool(self._history.get(sid))

    def resolve_clarification_context(
        self,
        session_id: str,
        question: str,
        entity_set_id: str,
        current_dataset_version: str | None = None,
    ) -> dict[str, Any] | None:
        if not session_id or not entity_set_id:
            return None
        self._prepare_session_access(session_id)

        history = self._history.get(session_id)
        if not history:
            return None
        latest_dataset_version = str((history[-1] if history else {}).get("dataset_version") or "").strip()
        if current_dataset_version is not None and latest_dataset_version != str(current_dataset_version or "").strip():
            self._pending_notices[session_id] = "Ngữ cảnh hội thoại đã được đặt lại vì dữ liệu vừa được import lại."
            return None

        source_set = self._find_entity_set_by_id(history, entity_set_id)
        if not source_set:
            return None

        target_entity_type = self._detect_target_entity_type(question)
        resolved_reference = self._build_resolved_reference_from_source_set(
            session_id=session_id,
            history=history,
            question=question,
            source_set=source_set,
            target_entity_type=target_entity_type,
        )
        if not resolved_reference:
            return None

        source_scope = resolved_reference.get("source_scope") or self._scope_from_entity_set(source_set)
        source_values = source_scope.get("scope_ids") or source_scope.get("scope_values") or []
        if not isinstance(source_values, list) or not source_values:
            return None

        root_anchor = self._resolve_session_scope(session_id, history, self._root_anchor.get(session_id))
        anchor_scope = resolved_reference.get("anchor_scope") or root_anchor
        anchor_values = []
        if isinstance(anchor_scope, dict):
            anchor_values = anchor_scope.get("scope_ids") or anchor_scope.get("scope_values") or []

        previous = history[-1]
        return {
            "previous_question": previous.get("question", ""),
            "previous_sql": previous.get("sql", ""),
            "previous_columns": list(previous.get("columns", []) or []),
            "previous_planner": previous.get("planner") or {},
            "dataset_version": previous.get("dataset_version", ""),
            "focus_dimension": str(source_scope.get("key_field", "")).strip().lower()
            or str(resolved_reference.get("source_key_field", "")).strip().lower(),
            "focus_values": source_values,
            "preview_focus_values": source_scope.get("preview")
            or resolved_reference.get("preview_source_values", [])
            or source_values[: self._max_values],
            "scope_size": len(source_values),
            "anchor_dimension": str((anchor_scope or {}).get("key_field", "")).strip().lower()
            if isinstance(anchor_scope, dict)
            else "",
            "anchor_values": anchor_values if isinstance(anchor_values, list) else [],
            "resolved_reference": resolved_reference,
            "enforce_scope": True,
            "ambiguity": {
                "is_ambiguous": False,
                "requires_clarification": False,
                "confidence": 1.0,
                "reason": "structured_clarification",
                "candidates": [],
            },
            "current_focus": dict(source_scope),
            "root_anchor": root_anchor,
            "scope_stack": list(self._scope_stack.get(session_id, [])),
            "active_focus_stack": list(self._active_focus_stack.get(session_id, [])),
        }

    def _detect_source_entity_type(self, question: str) -> str | None:
        return REGISTRY.detect_source_entity_type(question)

    def _detect_target_entity_type(self, question: str) -> str | None:
        return REGISTRY.detect_target_entity_type(question)

    @staticmethod
    def _infer_operation(question: str, source_entity_type: str, target_entity_type: str | None) -> str:
        q = (question or "").strip().lower()
        if target_entity_type and target_entity_type != source_entity_type:
            return "relationship_lookup"
        if re.search(r"(chi\s*tiết|đầy\s*đủ|toàn\s*bộ|detail)", q, flags=re.IGNORECASE):
            return "detail_lookup"
        return "summary_lookup"

    def _build_resolved_reference(
        self,
        session_id: str,
        history: deque[dict[str, Any]],
        question: str,
    ) -> tuple[dict[str, Any] | None, dict[str, Any] | None]:
        source_hint = self._detect_source_entity_type(question)
        target_entity_type = self._detect_target_entity_type(question)
        if not source_hint and not target_entity_type:
            return None, None

        source_set: dict[str, Any] | None = None
        ambiguity_info: dict[str, Any] | None = None
        recent_candidates = self._list_recent_focus_candidates(history, session_id)
        if recent_candidates:
            source_set, ambiguity_info = self._choose_source_from_candidates(recent_candidates, source_hint, target_entity_type)

        if not source_set:
            return None, ambiguity_info

        resolved = self._build_resolved_reference_from_source_set(
            session_id=session_id,
            history=history,
            question=question,
            source_set=source_set,
            target_entity_type=target_entity_type,
        )
        return resolved, ambiguity_info

    def _build_resolved_reference_from_source_set(
        self,
        *,
        session_id: str,
        history: deque[dict[str, Any]],
        question: str,
        source_set: dict[str, Any],
        target_entity_type: str | None = None,
        detail_level_override: str | None = None,
    ) -> dict[str, Any] | None:
        source_entity_type = str(source_set.get("entity_type", "")).strip().lower()
        source_values = source_set.get("scope_ids") or source_set.get("scope_values") or []
        if not source_entity_type or not isinstance(source_values, list) or not source_values:
            return None

        normalized_target = (target_entity_type or source_entity_type).strip().lower()
        operation = self._infer_operation(question, source_entity_type, normalized_target)
        override_detail = self._normalize_detail_level(detail_level_override)
        if operation == "summary_lookup" and override_detail == "detail":
            operation = "detail_lookup"

        relationship = self.ENTITY_GRAPH.get((source_entity_type, normalized_target), {})

        source_scope = self._scope_from_entity_set(source_set)
        anchor_scope = self._resolve_session_scope(session_id, history, self._root_anchor.get(session_id))
        if anchor_scope and not anchor_scope.get("scope_ids") and not anchor_scope.get("scope_values"):
            anchor_scope = None

        scope_values_for_filter = source_scope.get("scope_ids") or source_scope.get("scope_values") or []
        preview_source_values = source_scope.get("preview") or []
        source_key_field = str(source_scope.get("key_field", "")).strip().lower()

        return {
            "is_followup": True,
            "source_entity_type": source_entity_type,
            "source_entity_set_id": source_set.get("entity_set_id"),
            "source_turn_id": source_set.get("source_turn_id"),
            "source_key_field": source_key_field,
            "source_values": scope_values_for_filter,
            "preview_source_values": preview_source_values,
            "target_entity_type": normalized_target,
            "operation": operation,
            "detail_level": "detail" if operation == "detail_lookup" else override_detail,
            "relationship_path": relationship.get("relationship_path", []),
            "must_preserve_source_columns": relationship.get("must_preserve_source_columns", []),
            "source_scope": source_scope,
            "anchor_scope": anchor_scope,
        }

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
        self._prepare_session_access(session_id)
        if self._is_topic_reset(question):
            self._root_anchor.pop(session_id, None)
            self._current_focus.pop(session_id, None)
            self._active_focus_stack.pop(session_id, None)
            self._scope_stack.pop(session_id, None)

        self._turn_counters[session_id] += 1
        turn_id = f"turn_{self._turn_counters[session_id]}"

        trimmed_rows = rows[: self._max_rows]
        entity_sets = self._build_entity_sets(turn_id, question, columns, trimmed_rows, resolved_reference=resolved_reference)
        turn_memory = {
            "turn_id": turn_id,
            "question": question,
            "sql": sql,
            "columns": list(columns),
            "rows": trimmed_rows,
            "planner": planner or {},
            "dataset_version": str(dataset_version or "").strip(),
            "entity_sets": entity_sets,
            "active_focus": entity_sets[-1] if entity_sets else None,
        }
        self._history[session_id].append(turn_memory)

        for entity_set in entity_sets:
            self._active_focus_stack[session_id].append(
                {
                    "entity_type": entity_set.get("entity_type"),
                    "turn_id": turn_id,
                    "entity_set_id": entity_set.get("entity_set_id"),
                }
            )

        max_focus_stack = self._history[session_id].maxlen * 3
        if len(self._active_focus_stack[session_id]) > max_focus_stack:
            self._active_focus_stack[session_id] = self._active_focus_stack[session_id][-max_focus_stack:]

        is_followup_turn = bool(resolved_reference) or self._looks_like_followup(question) or self._looks_like_refinement_followup(question)
        if entity_sets:
            next_focus = entity_sets[-1]
            if isinstance(resolved_reference, dict) and resolved_reference:
                target_entity_type = str(resolved_reference.get("target_entity_type", "")).strip().lower()
                if target_entity_type:
                    matched = next((item for item in reversed(entity_sets) if str(item.get("entity_type", "")).strip().lower() == target_entity_type), None)
                    if matched:
                        next_focus = matched

            self._current_focus[session_id] = self._scope_from_entity_set(next_focus)
            self._push_scope(session_id, self._current_focus[session_id])

            if not is_followup_turn:
                anchor_set = self._select_anchor_entity_set(entity_sets, planner)
                if anchor_set:
                    self._root_anchor[session_id] = self._scope_from_entity_set(anchor_set)
            elif session_id not in self._root_anchor:
                self._root_anchor[session_id] = self._scope_from_entity_set(entity_sets[0])

    # ---------------- B3: RAG conversation threading ----------------

    def record_rag_turn(
        self,
        *,
        session_id: str,
        question: str,
        doc_ids: list[str],
        chunk_ids: list[str],
    ) -> None:
        """Persist the RAG breadcrumb for a session — IDs only, no raw content."""
        sid = str(session_id or "").strip()
        if not sid:
            return
        unique_docs = [d for d in dict.fromkeys(doc_ids) if d]
        unique_chunks = [c for c in dict.fromkeys(chunk_ids) if c]
        self._rag_state[sid] = {
            "doc_ids": unique_docs[:10],
            "chunk_ids": unique_chunks[:20],
        }

    def get_last_rag_doc_ids(self, session_id: str) -> list[str]:
        sid = str(session_id or "").strip()
        if not sid:
            return []
        state = self._rag_state.get(sid) or {}
        return list(state.get("doc_ids") or [])

    def get_last_rag_chunk_ids(self, session_id: str) -> list[str]:
        sid = str(session_id or "").strip()
        if not sid:
            return []
        state = self._rag_state.get(sid) or {}
        return list(state.get("chunk_ids") or [])

    def consume_pending_notice(self, session_id: str) -> str | None:
        sid = str(session_id or "").strip()
        if not sid:
            return None
        notice = str(self._pending_notices.pop(sid, "") or "").strip()
        return notice or None

    def get_followup_context(
        self,
        session_id: str,
        question: str,
        current_dataset_version: str | None = None,
    ) -> dict[str, Any] | None:
        if not session_id:
            return None
        self._prepare_session_access(session_id)

        looks_followup = self._looks_like_followup(question)
        looks_refinement = self._looks_like_refinement_followup(question)

        if self._is_topic_reset(question):
            self._root_anchor.pop(session_id, None)
            self._current_focus.pop(session_id, None)
            self._active_focus_stack.pop(session_id, None)
            self._scope_stack.pop(session_id, None)
            return None

        history = self._history.get(session_id)
        if not history:
            return None
        latest_dataset_version = str((history[-1] if history else {}).get("dataset_version") or "").strip()
        if current_dataset_version is not None and latest_dataset_version != str(current_dataset_version or "").strip():
            self._pending_notices[session_id] = "Ngữ cảnh hội thoại đã được đặt lại vì dữ liệu vừa được import lại."
            return None

        # Implicit KPI-topic switch (e.g. "OEE theo ngày…" after a customer/
        # revenue query): a temporal-refinement phrase makes this look like a
        # follow-up, so the customer scope would be inherited into an orthogonal
        # OEE plan (mixed customer:trend:oee → demands dim_customer, fails — prod
        # QA M2). Treat it as a fresh topic and clear focus, like an explicit reset.
        if self._is_kpi_topic_switch(question, (history[-1] or {}).get("planner") or {}):
            self._root_anchor.pop(session_id, None)
            self._current_focus.pop(session_id, None)
            self._active_focus_stack.pop(session_id, None)
            self._scope_stack.pop(session_id, None)
            return None

        if not looks_followup and looks_refinement:
            explicit_source = self._detect_source_entity_type(question)
            explicit_target = self._detect_target_entity_type(question)
            if explicit_source or explicit_target:
                previous_turn = history[-1] if history else {}
                previous_planner = previous_turn.get("planner") or {}
                previous_intent = self._entity_type_from_planner(previous_planner)
                explicit_entity = (explicit_target or explicit_source or "").strip().lower()
                # Keep refinement context when explicit mention restates the previous intent.
                if explicit_entity and previous_intent and explicit_entity == previous_intent:
                    pass
                else:
                    return None

        if self._looks_like_scope_backtrack(question):
            backtrack_scope = self._resolve_scope_backtrack(session_id, history, question)
            if backtrack_scope:
                self._current_focus[session_id] = dict(backtrack_scope)
                self._push_scope(session_id, backtrack_scope)
                focus_values = backtrack_scope.get("scope_ids") or backtrack_scope.get("scope_values") or []
                if isinstance(focus_values, list) and focus_values:
                    return {
                        "previous_question": (history[-1] if history else {}).get("question", ""),
                        "previous_sql": (history[-1] if history else {}).get("sql", ""),
                        "previous_columns": list((history[-1] if history else {}).get("columns", []) or []),
                        "previous_planner": (history[-1] if history else {}).get("planner") or {},
                        "dataset_version": (history[-1] if history else {}).get("dataset_version", ""),
                        "focus_dimension": str(backtrack_scope.get("key_field", "")).strip().lower(),
                        "focus_values": focus_values,
                        "preview_focus_values": backtrack_scope.get("preview") or focus_values[: self._max_values],
                        "scope_size": len(focus_values),
                        "ambiguity": {
                            "is_ambiguous": False,
                            "requires_clarification": False,
                            "confidence": 1.0,
                            "reason": "scope_backtrack",
                            "candidates": [],
                        },
                        "current_focus": dict(backtrack_scope),
                        "root_anchor": self._resolve_session_scope(session_id, history, self._root_anchor.get(session_id)),
                        "scope_stack": list(self._scope_stack.get(session_id, [])),
                        "active_focus_stack": list(self._active_focus_stack.get(session_id, [])),
                    }

        if not looks_followup and not looks_refinement:
            return None

        resolved_reference, ambiguity_info = self._build_resolved_reference(session_id, history, question)
        enforce_scope = True
        if looks_refinement and not looks_followup:
            previous_turn = history[-1]
            previous_planner = previous_turn.get("planner") or {}
            previous_intent = self._entity_type_from_planner(previous_planner)
            if previous_intent:
                preferred_source = self._find_latest_entity_set(history, previous_intent)
                if preferred_source:
                    resolved_reference = self._build_resolved_reference_from_source_set(
                        session_id=session_id,
                        history=history,
                        question=question,
                        source_set=preferred_source,
                        target_entity_type=previous_intent,
                        detail_level_override=previous_planner.get("detail_level"),
                    )
                    ambiguity_info = {
                        "is_ambiguous": False,
                        "requires_clarification": False,
                        "confidence": 1.0,
                        "reason": "refinement_keep_previous_intent",
                        "candidates": [],
                    }
                    enforce_scope = False

        root_anchor = self._resolve_session_scope(session_id, history, self._root_anchor.get(session_id))
        current_focus = self._resolve_session_scope(session_id, history, self._current_focus.get(session_id))
        if not resolved_reference:
            latest = history[-1]
            columns = latest.get("columns", [])
            rows = latest.get("rows", [])
            focus_dimension = self._select_focus_dimension(columns, rows)
            if not focus_dimension:
                # pmo_task_tracking answers carry their filters in the planner
                # rationale (pmo_*=… tags) and their dimension columns
                # (lead_department / task_group_name) are not REGISTRY entities, so
                # there is never a focus dimension here. Returning None made
                # run_pipeline treat the follow-up as a fresh question and serve a
                # context-free CACHED answer (golden M2b). Hand back the previous plan
                # with an empty scope; _apply_pmo_context_followup_to_fallback swaps
                # the entity. Only PMO plans carry "pmo_shape=", so no other template
                # is affected.
                previous_rationale = str((latest.get("planner") or {}).get("rationale") or "")
                if "pmo_shape=" in previous_rationale:
                    return {
                        "previous_question": latest.get("question", ""),
                        "previous_sql": latest.get("sql", ""),
                        "previous_columns": list(latest.get("columns", []) or []),
                        "previous_planner": latest.get("planner") or {},
                        "dataset_version": latest.get("dataset_version", ""),
                        "focus_dimension": "",
                        "focus_values": [],
                        "scope_size": 0,
                        "enforce_scope": False,
                        "ambiguity": ambiguity_info,
                        "current_focus": current_focus,
                        "root_anchor": root_anchor,
                        "scope_stack": list(self._scope_stack.get(session_id, [])),
                    }
                return None

            focus_values = self._extract_focus_values(rows, focus_dimension)
            if not focus_values:
                return None

            return {
                "previous_question": latest.get("question", ""),
                "previous_sql": latest.get("sql", ""),
                "previous_columns": list(latest.get("columns", []) or []),
                "previous_planner": latest.get("planner") or {},
                "dataset_version": latest.get("dataset_version", ""),
                "focus_dimension": focus_dimension,
                "focus_values": focus_values,
                "scope_size": len(focus_values),
                "enforce_scope": enforce_scope,
                "ambiguity": ambiguity_info,
                "current_focus": current_focus,
                "root_anchor": root_anchor,
                "scope_stack": list(self._scope_stack.get(session_id, [])),
            }

        source_scope = resolved_reference.get("source_scope") or {}
        source_values = source_scope.get("scope_ids") or source_scope.get("scope_values") or []
        if not isinstance(source_values, list) or not source_values:
            return None

        focus_dimension = str(source_scope.get("key_field", "")).strip().lower() or str(resolved_reference.get("source_key_field", "")).strip().lower()
        previous = history[-1]

        anchor_scope = resolved_reference.get("anchor_scope") or root_anchor
        anchor_values = []
        if isinstance(anchor_scope, dict):
            anchor_values = anchor_scope.get("scope_ids") or anchor_scope.get("scope_values") or []

        return {
            "previous_question": previous.get("question", ""),
            "previous_sql": previous.get("sql", ""),
            "previous_columns": list(previous.get("columns", []) or []),
            "previous_planner": previous.get("planner") or {},
            "dataset_version": previous.get("dataset_version", ""),
            "focus_dimension": focus_dimension,
            "focus_values": source_values,
            "preview_focus_values": source_scope.get("preview") or resolved_reference.get("preview_source_values", []) or source_values[: self._max_values],
            "scope_size": len(source_values),
            "anchor_dimension": str((anchor_scope or {}).get("key_field", "")).strip().lower() if isinstance(anchor_scope, dict) else "",
            "anchor_values": anchor_values if isinstance(anchor_values, list) else [],
            "resolved_reference": resolved_reference,
            "enforce_scope": enforce_scope,
            "ambiguity": ambiguity_info,
            "current_focus": current_focus,
            "root_anchor": root_anchor,
            "scope_stack": list(self._scope_stack.get(session_id, [])),
            "active_focus_stack": list(self._active_focus_stack.get(session_id, [])),
        }

    def _entity_type_from_planner(self, planner: dict[str, Any] | None) -> str | None:
        if not isinstance(planner, dict) or not planner:
            return None

        intent = str(planner.get("intent", "")).strip().lower()
        if intent in self.ENTITY_CONFIG:
            return intent

        dimensions = planner.get("dimensions") or []
        if isinstance(dimensions, list):
            for dimension in dimensions:
                normalized = str(dimension).strip().lower()
                mapped = self.DIMENSION_TO_ENTITY_TYPE.get(normalized)
                if mapped:
                    return mapped
        return None

    def _select_anchor_entity_set(
        self,
        entity_sets: list[dict[str, Any]],
        planner: dict[str, Any] | None,
    ) -> dict[str, Any] | None:
        if not entity_sets:
            return None

        expected_type = self._entity_type_from_planner(planner)
        if expected_type:
            matched = next(
                (
                    item
                    for item in entity_sets
                    if str(item.get("entity_type", "")).strip().lower() == expected_type
                ),
                None,
            )
            if matched:
                return matched

        return entity_sets[0]
