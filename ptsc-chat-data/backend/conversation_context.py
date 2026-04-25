from collections import defaultdict, deque
from typing import Any
import re


FOLLOWUP_MARKERS = re.compile(
    r"((các|những|nhóm|list|danh\s*sách).*(này|trên|đó|kể\s*trên|vừa\s*(nêu|nói|nhắc|liệt\s*kê)|đang\s*(nhắc\s*tới|đề\s*cập)))|"
    r"(như\s*(trên|đã\s*(nêu|nói|liệt\s*kê))|ở\s*(trên|câu\s*trước)|trước\s*đó|phía\s*trên|nói\s*trên|vừa\s*(phân\s*tích|hỏi)|đề\s*cập\s*ở\s*trên|"
    r"mentioned\s*above|same\s*as\s*above|same\s*group|these|those)",
    flags=re.IGNORECASE,
)

REFINEMENT_MARKERS = re.compile(
    r"(top\s*\d+|lấy\s*(top\s*)?\d+|limit\s*\d+|chỉ\s*(lấy\s*)?top\s*\d+|"
    r"chỉ\s*lấy\s*\d+|giảm\s*còn\s*\d+|rút\s*gọn\s*còn\s*\d+|"
    r"just\s*top\s*\d+|only\s*top\s*\d+|only\s*\d+|"
    r"top\s*\d+\s*(thôi|nha|nhé)|lấy\s*top\s*\d+\s*thôi)",
    flags=re.IGNORECASE,
)


class SessionContextStore:
    def __init__(
        self,
        max_turns: int = 6,
        max_rows: int = 100,
        max_values: int = 8,
        clarify_confidence_threshold: float = 0.88,
        clarify_confidence_gap_threshold: float = 0.12,
    ):
        self._history: dict[str, deque[dict[str, Any]]] = defaultdict(lambda: deque(maxlen=max_turns))
        self._turn_counters: dict[str, int] = defaultdict(int)
        self._active_focus_stack: dict[str, list[dict[str, Any]]] = defaultdict(list)
        self._max_rows = max_rows
        self._max_values = max_values
        self._clarify_confidence_threshold = max(0.0, min(1.0, float(clarify_confidence_threshold)))
        self._clarify_confidence_gap_threshold = max(0.0, min(1.0, float(clarify_confidence_gap_threshold)))

    ENTITY_CONFIG: dict[str, dict[str, list[str] | str]] = {
        "project": {
            "name_fields": ["project_name"],
            "id_fields": ["project_id"],
            "fallback_key": "project_name",
        },
        "customer": {
            "name_fields": ["customer_name"],
            "id_fields": ["customer_id"],
            "fallback_key": "customer_name",
        },
        "contract": {
            "name_fields": ["contract_name"],
            "id_fields": ["contract_id"],
            "fallback_key": "contract_name",
        },
    }

    ENTITY_GRAPH: dict[tuple[str, str], dict[str, Any]] = {
        ("project", "customer"): {
            "relationship_path": ["project", "contract", "customer"],
            "must_preserve_source_columns": ["project_name"],
        },
        ("customer", "project"): {
            "relationship_path": ["customer", "contract", "project"],
            "must_preserve_source_columns": ["customer_name"],
        },
        ("project", "contract"): {
            "relationship_path": ["project", "contract"],
            "must_preserve_source_columns": ["project_name"],
        },
        ("contract", "project"): {
            "relationship_path": ["contract", "project"],
            "must_preserve_source_columns": ["contract_name"],
        },
        ("customer", "contract"): {
            "relationship_path": ["customer", "contract"],
            "must_preserve_source_columns": ["customer_name"],
        },
        ("contract", "customer"): {
            "relationship_path": ["contract", "customer"],
            "must_preserve_source_columns": ["contract_name"],
        },
    }

    SOURCE_ENTITY_PATTERN = {
        "project": re.compile(r"(các|những|danh\s*sách|list|nhóm).*(dự\s*án|du\s*an|project).*(này|đó|trên|kể\s*trên)", flags=re.IGNORECASE),
        "customer": re.compile(r"(các|những|danh\s*sách|list|nhóm).*(khách\s*hàng|khach\s*hang|customer).*(này|đó|trên|kể\s*trên)", flags=re.IGNORECASE),
        "contract": re.compile(r"(các|những|danh\s*sách|list|nhóm).*(hợp\s*đồng|hop\s*dong|contract).*(này|đó|trên|kể\s*trên)", flags=re.IGNORECASE),
    }

    TARGET_ENTITY_PATTERN = {
        "project": re.compile(r"(dự\s*án|du\s*an|projects?)", flags=re.IGNORECASE),
        "customer": re.compile(r"(khách\s*hàng|khach\s*hang|customers?)", flags=re.IGNORECASE),
        "contract": re.compile(r"(hợp\s*đồng|hop\s*dong|contracts?)", flags=re.IGNORECASE),
    }

    @staticmethod
    def _looks_like_followup(question: str) -> bool:
        return bool(FOLLOWUP_MARKERS.search(question.strip().lower()))

    @staticmethod
    def _looks_like_refinement_followup(question: str) -> bool:
        return bool(REFINEMENT_MARKERS.search(question.strip().lower()))

    @staticmethod
    def _select_focus_dimension(columns: list[str], rows: list[dict[str, Any]]) -> str | None:
        preferred = ("project_name", "customer_name", "contract_name", "business_unit")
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
        # Policy: auto-pick above threshold, ask clarify below threshold when ambiguous.
        needs_clarification = len(scored) > 1 and top_confidence < self._clarify_confidence_threshold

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
                }
                for confidence, candidate in scored[:3]
            ],
        }

        return top_candidate, ambiguity_info

    def _detect_source_entity_type(self, question: str) -> str | None:
        q = (question or "").strip()
        for entity_type, pattern in self.SOURCE_ENTITY_PATTERN.items():
            if pattern.search(q):
                return entity_type
        if re.search(r"(các\s*cái\s*này|nhóm\s*này|danh\s*sách\s*này|những\s*điều\s*này)", q, flags=re.IGNORECASE):
            return "generic"
        return None

    def _detect_target_entity_type(self, question: str) -> str | None:
        q = (question or "").strip()
        best_match: tuple[int, str] | None = None
        for entity_type, pattern in self.TARGET_ENTITY_PATTERN.items():
            for match in pattern.finditer(q):
                position = match.start()
                if best_match is None or position > best_match[0]:
                    best_match = (position, entity_type)
        if not best_match:
            return None
        return best_match[1]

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

        source_entity_type = str(source_set.get("entity_type", "")).strip().lower()
        source_key_field = str(source_set.get("key_field", "")).strip().lower()
        source_values = source_set.get("scope_ids") or source_set.get("scope_values") or []
        if not isinstance(source_values, list) or not source_values:
            return None, ambiguity_info

        preview_source_values = source_set.get("ids") or source_set.get("values") or []
        if not isinstance(preview_source_values, list):
            preview_source_values = []

        normalized_target = (target_entity_type or source_entity_type).strip().lower()
        operation = self._infer_operation(question, source_entity_type, normalized_target)
        relationship = self.ENTITY_GRAPH.get((source_entity_type, normalized_target), {})

        return {
            "is_followup": True,
            "source_entity_type": source_entity_type,
            "source_entity_set_id": source_set.get("entity_set_id"),
            "source_turn_id": source_set.get("source_turn_id"),
            "source_key_field": source_key_field,
            "source_values": source_values,
            "preview_source_values": preview_source_values,
            "target_entity_type": normalized_target,
            "operation": operation,
            "detail_level": "detail" if operation == "detail_lookup" else "summary",
            "relationship_path": relationship.get("relationship_path", []),
            "must_preserve_source_columns": relationship.get("must_preserve_source_columns", []),
        }, ambiguity_info

    def record_turn(
        self,
        session_id: str,
        question: str,
        sql: str,
        columns: list[str],
        rows: list[dict[str, Any]],
        resolved_reference: dict[str, Any] | None = None,
        planner: dict[str, Any] | None = None,
    ) -> None:
        if not session_id:
            return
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

    def get_followup_context(self, session_id: str, question: str) -> dict[str, Any] | None:
        if not session_id:
            return None

        history = self._history.get(session_id)
        if not history:
            return None

        if not self._looks_like_followup(question) and not self._looks_like_refinement_followup(question):
            return None

        resolved_reference, ambiguity_info = self._build_resolved_reference(session_id, history, question)
        if not resolved_reference:
            latest = history[-1]
            columns = latest.get("columns", [])
            rows = latest.get("rows", [])
            focus_dimension = self._select_focus_dimension(columns, rows)
            if not focus_dimension:
                return None

            focus_values = self._extract_focus_values(rows, focus_dimension)
            if not focus_values:
                return None

            return {
                "previous_question": latest.get("question", ""),
                "previous_sql": latest.get("sql", ""),
                "previous_planner": latest.get("planner") or {},
                "focus_dimension": focus_dimension,
                "focus_values": focus_values,
                "scope_size": len(focus_values),
                "ambiguity": ambiguity_info,
            }

        source_values = resolved_reference.get("source_values") or []
        if not isinstance(source_values, list) or not source_values:
            return None

        focus_dimension = str(resolved_reference.get("source_key_field", "")).strip().lower()
        previous = history[-1]

        return {
            "previous_question": previous.get("question", ""),
            "previous_sql": previous.get("sql", ""),
            "previous_planner": previous.get("planner") or {},
            "focus_dimension": focus_dimension,
            "focus_values": source_values,
            "preview_focus_values": resolved_reference.get("preview_source_values", []) or source_values[: self._max_values],
            "scope_size": len(source_values),
            "resolved_reference": resolved_reference,
            "ambiguity": ambiguity_info,
            "active_focus_stack": list(self._active_focus_stack.get(session_id, [])),
        }