from collections import defaultdict, deque
from typing import Any
import re


FOLLOWUP_MARKERS = re.compile(
    r"((các|những|nhóm|list|danh\s*sách).*(này|trên|đó|kể\s*trên|vừa\s*(nêu|nói|nhắc|liệt\s*kê)|đang\s*(nhắc\s*tới|đề\s*cập)))|"
    r"(như\s*(trên|đã\s*(nêu|nói|liệt\s*kê))|ở\s*(trên|câu\s*trước)|trước\s*đó|phía\s*trên|nói\s*trên|vừa\s*(phân\s*tích|hỏi)|đề\s*cập\s*ở\s*trên|"
    r"mentioned\s*above|same\s*as\s*above|same\s*group|these|those)",
    flags=re.IGNORECASE,
)


class SessionContextStore:
    def __init__(self, max_turns: int = 6, max_rows: int = 30, max_values: int = 8):
        self._history: dict[str, deque[dict[str, Any]]] = defaultdict(lambda: deque(maxlen=max_turns))
        self._max_rows = max_rows
        self._max_values = max_values

    @staticmethod
    def _looks_like_followup(question: str) -> bool:
        return bool(FOLLOWUP_MARKERS.search(question.strip().lower()))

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

    def record_turn(
        self,
        session_id: str,
        question: str,
        sql: str,
        columns: list[str],
        rows: list[dict[str, Any]],
    ) -> None:
        if not session_id:
            return
        self._history[session_id].append(
            {
                "question": question,
                "sql": sql,
                "columns": list(columns),
                "rows": rows[: self._max_rows],
            }
        )

    def get_followup_context(self, session_id: str, question: str) -> dict[str, Any] | None:
        if not session_id or not self._looks_like_followup(question):
            return None

        history = self._history.get(session_id)
        if not history:
            return None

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
            "focus_dimension": focus_dimension,
            "focus_values": focus_values,
            "scope_size": len(focus_values),
        }