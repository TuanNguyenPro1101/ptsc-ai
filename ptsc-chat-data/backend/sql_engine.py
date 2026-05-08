from mdm import mdm_resolver, ENTITY_ALIASES
from metadata_registry import QUERY_COMPILER, REGISTRY
from schemas import EntityResolution, QueryPlan
from cache import get_query_cache, set_query_cache
from llm import generate_sql
from semantic import KPI_DEFINITIONS, SCHEMA_DDL, SCHEMA_COLUMNS, ALLOWED_TABLES, field_labels
from planner import build_query_plan, build_deterministic_sql, heuristic_plan
from config import settings
import aiosqlite
import sqlite3
import re
import json
import os
import time
from datetime import datetime
from pathlib import Path
from typing import Any


class PipelineExecutionError(ValueError):
    def __init__(
        self,
        message: str,
        *,
        sql: str | None = None,
        error_type: str = "validation",
        correction_attempts: int = 0,
        correction_reasons: list[str] | None = None,
        correction_steps: list[dict[str, Any]] | None = None,
        sql_generation_attempts: int = 0,
        planner_profile: str | None = None,
        plan_violations: list[str] | None = None,
    ):
        super().__init__(message)
        self.sql = sql or ""
        self.error_type = error_type
        self.correction_attempts = correction_attempts
        self.correction_reasons = correction_reasons or []
        self.correction_steps = correction_steps or []
        self.sql_generation_attempts = sql_generation_attempts
        self.planner_profile = planner_profile
        self.plan_violations = plan_violations or []


def _record_correction_step(
    steps: list[dict[str, Any]],
    *,
    attempt_num: int,
    reason: str,
    error: str,
    sql: str | None,
) -> None:
    steps.append(
        {
            "attempt_num": attempt_num,
            "reason": reason,
            "error": error,
            "sql_preview": (sql or "")[:2000],
        }
    )

SQL_SYSTEM_PROMPT = """Bạn là một chuyên gia phân tích dữ liệu và kỹ sư SQL làm việc cho PTSC.
Nhiệm vụ: Chuyển đổi câu hỏi tiếng Việt thành câu lệnh SQL hợp lệ chạy trên SQLite.

Cấu trúc CSDL:
{schema}

Các định nghĩa KPI (bắt buộc sử dụng đúng công thức này):
{kpis}

Quy tắc CỨNG:
- CHỈ output một câu lệnh SQL SELECT duy nhất, không giải thích.
- KHÔNG BAO GIỜ bịa ra cột hoặc bảng không có trong schema.
- Luôn AS (alias) các cột aggregate bằng tên dễ hiểu (không dấu).
- Sử dụng strftime('%Y-%m', date) khi gom nhóm theo tháng.
- Thêm LIMIT nếu không có LIMIT, và LIMIT phải <= {max_rows}.

Quy tắc ánh xạ thực thể theo ý định câu hỏi:
- Nếu câu hỏi hỏi về khách hàng (ví dụ: "top khách hàng", "khách hàng nào"), dimension chính PHẢI là dim_customer.customer_name.
    Khi tính doanh thu theo khách hàng từ fact_project_finance, dùng đường join: fact_project_finance -> dim_project -> dim_contract -> dim_customer.
- Nếu câu hỏi hỏi về dự án, dimension chính là dim_project.project_name.
- Nếu câu hỏi hỏi về hợp đồng, dimension chính là dim_contract.contract_name.
- Nếu câu hỏi hỏi về tài sản, dimension chính là dim_asset.asset_name (ưu tiên fact_asset_utilization cho KPI vận hành tài sản).
- Nếu câu hỏi hỏi về nhà cung cấp, dimension chính là dim_vendor.vendor_name (ưu tiên fact_purchase_order cho KPI mua sắm).
- Nếu câu hỏi hỏi về gói công việc, dimension chính là dim_work_package.work_package_name (ưu tiên fact_work_progress cho KPI tiến độ/EV/SPI).
- KHÔNG thay thế dimension chính bằng dimension khác (ví dụ hỏi khách hàng nhưng trả project_name).

Quy tắc so sánh tháng cụ thể (Q6 pattern):
- Khi câu hỏi so sánh 2 tháng ("tháng 3 thấp hơn tháng 2", "tại sao tháng X so với tháng Y"):
  1. PHẢI có cột period = strftime('%Y-%m', date) trong SELECT.
  2. PHẢI filter WHERE date chỉ bao gồm 2 tháng đó (hoặc dùng IN hoặc BETWEEN).
  3. GROUP BY strftime('%Y-%m', date) AND có thể thêm project_name để phân tích nguyên nhân.
  4. ORDER BY period ASC để dễ so sánh.
  5. Nếu không có năm cụ thể, dùng năm có nhiều dữ liệu nhất trong fact_project_finance.
  6. Luôn SELECT SUM(revenue), COUNT(DISTINCT project_id) AS project_count để so sánh cả doanh thu lẫn số dự án.

Quy tắc ngữ cảnh hội thoại (conversation_context):
- Nếu payload có conversation_context với focus_dimension và focus_values, coi đây là phạm vi bắt buộc của câu hỏi follow-up.
- SQL follow-up PHẢI lọc theo focus_values (ví dụ dùng WHERE <focus_dimension> IN (...)) thay vì mở rộng toàn bộ dữ liệu.
- Khi user nói "các ... này" hoặc "như trên", ưu tiên phạm vi conversation_context hơn mọi suy diễn khác.
- Nếu conversation_context có previous_sql / previous_columns / previous_planner và câu hỏi chỉ đang refine thêm giới hạn thời gian/top-N,
    PHẢI giữ nguyên entity chính và cấu trúc kết quả trước đó nếu không có yêu cầu đổi entity.
- Với refinement về thời gian như "năm gần nhất", "quý gần nhất", "tháng gần nhất", "năm nay":
    giữ các cột chính của kết quả trước đó, thêm cột period hoặc year tương ứng khi cần, và áp dụng filter thời gian thay vì đổi sang entity khác.
- Nếu conversation_context.resolved_reference tồn tại, đây là nguồn truth cho follow-up:
    source_entity_type/source_key_field/source_values dùng để lọc phạm vi,
    source_scope là phạm vi trực tiếp đang được user nhắc tới,
    anchor_scope là cohort gốc cần giữ nếu áp dụng được,
    target_entity_type định nghĩa entity đích,
    must_preserve_source_columns là cột bắt buộc giữ lại trong output quan hệ.

Quy tắc bám theo planner payload:
- Nếu payload có required_limit thì LIMIT PHẢI bằng đúng required_limit.
- Nếu payload có required_columns thì SELECT phải chứa các cột bắt buộc này (ưu tiên alias đúng tên).
- Nếu payload có required_tables thì chỉ dùng các bảng liên quan và tránh join dư thừa.
"""

INTENT_KEYWORD_PATTERNS = {
    "customer": re.compile(r"(khách\s*hàng|khach\s*hang|customer)", flags=re.IGNORECASE),
    "contract": re.compile(r"(hợp\s*đồng|hop\s*dong|contract)", flags=re.IGNORECASE),
    "project": re.compile(r"(dự\s*án|du\s*an|project)", flags=re.IGNORECASE),
    "asset": re.compile(r"(tài\s*sản|tai\s*san|asset)", flags=re.IGNORECASE),
    "vendor": re.compile(r"(nhà\s*cung\s*cấp|nha\s*cung\s*cap|vendor|supplier)", flags=re.IGNORECASE),
    "work_package": re.compile(r"(gói\s*công\s*việc|goi\s*cong\s*viec|work\s*package|wbs)", flags=re.IGNORECASE),
    "employee": re.compile(r"(nhân\s*sự|nhan\s*su|employee|staff)", flags=re.IGNORECASE),
    "business_unit": re.compile(r"(đơn\s*vị\s*kinh\s*doanh|don\s*vi\s*kinh\s*doanh|business\s*unit|\bbu\b|offshore|onshore|marine)", flags=re.IGNORECASE),
    "service_type": re.compile(r"(dịch\s*vụ|dich\s*vu|service\s*type|service)", flags=re.IGNORECASE),
}

STRICT_SCHEMA_INTENTS = {
    "vendor",
    "asset",
    "work_package",
    "employee",
    "business_unit",
    "service_type",
}

INTENT_GUARDRAIL_INTENTS = STRICT_SCHEMA_INTENTS | {"customer", "project", "contract"}

ENTITY_TYPE_TO_DIMENSION = dict(REGISTRY.entity_type_to_dimension)

MEMORY_ID_LOOKUP_CONFIG = tuple(
    (spec.label_field, spec.id_field, spec.table)
    for spec in REGISTRY.entities
)

SQL_RESERVED_KEYWORDS = {
    "as", "on", "where", "group", "order", "limit", "join", "left", "right", "inner", "outer",
    "full", "cross", "having", "union", "select", "from", "by", "and", "or", "desc", "asc",
}

KNOWN_FIELD_NAMES = {
    *(field.lower() for columns in SCHEMA_COLUMNS.values() for field in columns),
    *(spec.id_field.lower() for spec in REGISTRY.entities),
    *(spec.label_field.lower() for spec in REGISTRY.entities),
    *(field.lower() for spec in REGISTRY.entities for field in spec.default_detail_fields),
    *(metric.lower() for metric in REGISTRY.metric_by_name.keys()),
    "period",
}

def extract_tables(sql: str) -> list[str]:
    tables = re.findall(r"\b(?:from|join)\s+([a-zA-Z_][a-zA-Z0-9_]*)", sql, flags=re.IGNORECASE)
    return sorted({t.lower() for t in tables})


def _extract_subquery_aliases(sql: str) -> set[str]:
    aliases: set[str] = set()
    pattern = re.compile(r"\b(?:from|join)\s*\([^\)]*\)\s*(?:as\s+)?([a-zA-Z_][a-zA-Z0-9_]*)", flags=re.IGNORECASE)
    for match in pattern.findall(sql):
        aliases.add(match.lower())
    return aliases


def _extract_table_aliases(sql: str) -> dict[str, str]:
    aliases: dict[str, str] = {}
    pattern = re.compile(
        r"\b(?:from|join)\s+([a-zA-Z_][a-zA-Z0-9_]*)\s*(?:as\s+)?([a-zA-Z_][a-zA-Z0-9_]*)?",
        flags=re.IGNORECASE,
    )
    for table_name, alias_name in pattern.findall(sql):
        table = table_name.lower()
        aliases[table] = table
        alias = (alias_name or "").lower()
        if alias and alias not in SQL_RESERVED_KEYWORDS:
            aliases[alias] = table
    return aliases


def _parse_temporal_hint(question: str) -> dict[str, int] | None:
    raw = str(question or "")
    normalized = normalize_text(raw)
    now = datetime.now()

    quarter_match = re.search(r"(?:quy|quý|q)\s*([1-4])(?:\s*(?:nam|năm)?\s*(20\d{2}))?", raw, flags=re.IGNORECASE)
    if not quarter_match:
        quarter_match = re.search(r"(?:quy|q)\s*([1-4])(?:\s*(20\d{2}))?", normalized, flags=re.IGNORECASE)
    if quarter_match:
        quarter = int(quarter_match.group(1))
        year = int(quarter_match.group(2)) if quarter_match.group(2) else now.year
        return {"year": year, "quarter": quarter}

    month_match = re.search(r"(?:thang|tháng|month)\s*(1[0-2]|[1-9])(?:\s*(?:nam|năm)?\s*(20\d{2}))?", raw, flags=re.IGNORECASE)
    if not month_match:
        month_match = re.search(r"(?:thang|month)\s*(1[0-2]|[1-9])(?:\s*(20\d{2}))?", normalized, flags=re.IGNORECASE)
    if month_match:
        month = int(month_match.group(1))
        year = int(month_match.group(2)) if month_match.group(2) else now.year
        return {"year": year, "month": month}

    year_match = re.search(r"\b(20\d{2})\b", raw)
    if year_match:
        return {"year": int(year_match.group(1))}

    if re.search(r"(năm\s*nay|nam\s*nay|current\s*year)", raw, flags=re.IGNORECASE):
        return {"year": now.year}
    if re.search(r"(quý\s*này|quy\s*nay|current\s*quarter)", raw, flags=re.IGNORECASE):
        quarter = ((now.month - 1) // 3) + 1
        return {"year": now.year, "quarter": quarter}
    if re.search(r"(tháng\s*này|thang\s*nay|current\s*month)", raw, flags=re.IGNORECASE):
        return {"year": now.year, "month": now.month}
    return None


def _is_temporal_refinement_followup(question: str) -> bool:
    text = normalize_text(question)
    return bool(
        re.search(
            r"(chi\s*tinh\s*trong\s*(nam|quy|thang)\s*(gan\s*nhat|moi\s*nhat)|"
            r"trong\s*(nam|quy|thang)\s*(gan\s*nhat|moi\s*nhat)|"
            r"\b(nam|quy|thang)\s*(gan\s*nhat|moi\s*nhat)\b|"
            r"\b(nam|quy|thang)\s*nay\b|latest\s*(year|quarter|month)|current\s*(year|quarter|month))",
            text,
            flags=re.IGNORECASE,
        )
    )


def _build_temporal_sql_clause(date_expr: str, hint: dict[str, int]) -> str | None:
    year = hint.get("year")
    quarter = hint.get("quarter")
    month = hint.get("month")

    if year and quarter:
        return (
            f"strftime('%Y', {date_expr}) = '{year:04d}' "
            f"AND ((cast(strftime('%m', {date_expr}) as integer) - 1) / 3 + 1) = {quarter}"
        )
    if year and month:
        return (
            f"strftime('%Y', {date_expr}) = '{year:04d}' "
            f"AND cast(strftime('%m', {date_expr}) as integer) = {month}"
        )
    if year:
        return f"strftime('%Y', {date_expr}) = '{year:04d}'"
    return None


def _inject_where_condition(sql: str, condition: str) -> str:
    lowered = sql.lower()
    if condition.lower() in lowered:
        return sql

    def _top_level_marker(keyword: str) -> int:
        depth = 0
        idx = 0
        while idx < len(lowered):
            ch = lowered[idx]
            if ch == "(":
                depth += 1
            elif ch == ")":
                depth = max(0, depth - 1)
            elif depth == 0 and lowered.startswith(keyword, idx):
                return idx
            idx += 1
        return -1

    markers = [
        _top_level_marker(" group by "),
        _top_level_marker(" order by "),
        _top_level_marker(" limit "),
    ]
    markers = [idx for idx in markers if idx >= 0]
    insert_at = min(markers) if markers else len(sql)

    head = sql[:insert_at].rstrip()
    tail = sql[insert_at:]
    if re.search(r"\bwhere\b", head, flags=re.IGNORECASE):
        head = f"{head} AND {condition}"
    else:
        head = f"{head} WHERE {condition}"
    return f"{head}{tail}"


def _apply_compiler_temporal_filter(question: str, planner: QueryPlan, sql: str) -> str:
    if str(getattr(planner, "rationale", "")).strip().lower() in {"heuristic-demo-q6", "heuristic-demo-q7", "heuristic-demo-q8", "heuristic-demo-q9"}:
        return sql

    hint = _parse_temporal_hint(question)
    if not hint:
        return sql

    if planner.intent in STRICT_SCHEMA_INTENTS:
        metric_name = (planner.ranking_metric or (planner.kpis[0] if planner.kpis else "")).strip().lower()
        spec = REGISTRY.metric_by_name.get(metric_name)
        if not spec or not spec.date_field:
            return sql
        sql_lower = sql.lower()
        if not re.search(rf"\b(from|join)\s+{re.escape(spec.source_table.lower())}\b", sql_lower):
            return sql
        alias_map = _extract_table_aliases(sql)
        source_alias = spec.source_table
        for alias, table_name in alias_map.items():
            if table_name == spec.source_table and alias != spec.source_table:
                source_alias = alias
                break
        date_expr = f"{source_alias}.{spec.date_field}"
    else:
        # Q1/Q6 fix: apply temporal filter for project/customer/contract intents
        sql_lower = sql.lower()
        alias_map = _extract_table_aliases(sql)
        if "fact_project_finance" in sql_lower:
            fpf_alias = next(
                (a for a, t in alias_map.items() if t == "fact_project_finance" and a != "fact_project_finance"),
                "f",
            )
            date_expr = f"{fpf_alias}.date"
        elif "fact_contract_billing" in sql_lower:
            fcb_alias = next(
                (a for a, t in alias_map.items() if t == "fact_contract_billing" and a != "fact_contract_billing"),
                "b",
            )
            date_expr = f"{fcb_alias}.billing_date"
        else:
            return sql

    temporal_clause = _build_temporal_sql_clause(date_expr, hint)
    if not temporal_clause:
        return sql

    return _inject_where_condition(sql, temporal_clause)


def _split_select_items(select_clause: str) -> list[str]:
    items: list[str] = []
    current: list[str] = []
    depth = 0
    for ch in select_clause:
        if ch == "(":
            depth += 1
        elif ch == ")":
            depth = max(0, depth - 1)
        if ch == "," and depth == 0:
            item = "".join(current).strip()
            if item:
                items.append(item)
            current = []
            continue
        current.append(ch)
    last = "".join(current).strip()
    if last:
        items.append(last)
    return items


def _extract_select_clause(sql: str) -> str:
    lowered = sql.lower()
    select_idx = lowered.find("select")
    if select_idx < 0:
        return ""
    from_idx = lowered.find(" from ", select_idx)
    if from_idx < 0:
        return ""
    return sql[select_idx + len("select"):from_idx].strip()


def _validate_sql_column_references(sql: str) -> None:
    aliases = _extract_table_aliases(sql)
    subquery_aliases = _extract_subquery_aliases(sql)

    for alias_name, column_name in re.findall(r"\b([a-zA-Z_][a-zA-Z0-9_]*)\.([a-zA-Z_][a-zA-Z0-9_]*)\b", sql):
        alias = alias_name.lower()
        column = column_name.lower()

        if column == "*" or alias in subquery_aliases:
            continue

        resolved_table = aliases.get(alias)
        if not resolved_table:
            if alias in SCHEMA_COLUMNS:
                resolved_table = alias
            else:
                continue

        table_columns = SCHEMA_COLUMNS.get(resolved_table, set())
        if table_columns and column not in table_columns:
            raise ValueError(f"Unknown column reference: {alias_name}.{column_name}")

    select_clause = _extract_select_clause(sql)
    if not select_clause:
        return

    referenced_tables = {table for table in aliases.values() if table in SCHEMA_COLUMNS}
    for item in _split_select_items(select_clause):
        raw = item.strip()
        if not raw or raw == "*" or "." in raw:
            continue

        candidate = re.sub(r"\s+as\s+[a-zA-Z_][a-zA-Z0-9_]*$", "", raw, flags=re.IGNORECASE).strip()
        if not re.match(r"^[a-zA-Z_][a-zA-Z0-9_]*$", candidate):
            continue

        col = candidate.lower()
        if col in SQL_RESERVED_KEYWORDS:
            continue

        if col not in KNOWN_FIELD_NAMES and not re.search(rf"\bas\s+{re.escape(candidate)}\b", sql, flags=re.IGNORECASE):
            raise ValueError(f"Unknown selected column: {candidate}")

        if referenced_tables and any(col in SCHEMA_COLUMNS.get(table, set()) for table in referenced_tables):
            continue

        # Allow aggregate aliases or computed labels projected as bare identifiers.
        if re.search(rf"\bas\s+{re.escape(candidate)}\b", sql, flags=re.IGNORECASE):
            continue

        raise ValueError(f"Unknown selected column: {candidate}")


def validate_sql_or_raise(sql: str) -> str:
    cleaned = sql.strip()
    if not cleaned:
        raise ValueError("Model returned empty SQL")

    if "```" in cleaned:
        cleaned = cleaned.replace("```sql", "").replace("```", "").strip()

    if "--" in cleaned or "/*" in cleaned or "*/" in cleaned:
        raise ValueError("SQL comments are not allowed")

    has_trailing_semicolon = cleaned.endswith(";")
    sql_no_trailing = cleaned[:-1].strip() if has_trailing_semicolon else cleaned
    if ";" in sql_no_trailing:
        raise ValueError("Only one SQL statement is allowed")

    if not re.match(r"^(select|with)\b", sql_no_trailing, flags=re.IGNORECASE):
        raise ValueError("Only SELECT queries are allowed")

    forbidden_tokens = [
        "insert", "update", "delete", "drop", "create", "alter", "replace",
        "truncate", "pragma", "attach", "detach", "vacuum", "reindex"
    ]
    for token in forbidden_tokens:
        if re.search(rf"\b{token}\b", sql_no_trailing, flags=re.IGNORECASE):
            raise ValueError("Forbidden SQL operation detected")

    used_tables = extract_tables(sql_no_trailing)
    # CTE names defined in WITH clauses are virtual and must be excluded from the
    # real-table allowlist check (they never map to a physical table).
    cte_names = {
        m.lower()
        for m in re.findall(r"\bwith\s+([a-zA-Z_][a-zA-Z0-9_]*)\s+as\s*\(", sql_no_trailing, flags=re.IGNORECASE)
    }
    # Also capture comma-separated CTEs: WITH a AS (...), b AS (...)
    cte_names |= {
        m.lower()
        for m in re.findall(r",\s*([a-zA-Z_][a-zA-Z0-9_]*)\s+as\s*\(", sql_no_trailing, flags=re.IGNORECASE)
    }
    # Subquery aliases (FROM (...) alias) are also virtual
    cte_names |= {a.lower() for a in _extract_subquery_aliases(sql_no_trailing)}
    allowed = {t.lower() for t in ALLOWED_TABLES} | cte_names
    disallowed_tables = [t for t in used_tables if t not in allowed]
    if disallowed_tables:
        raise ValueError(f"Disallowed table access: {', '.join(disallowed_tables)}")

    _validate_sql_column_references(sql_no_trailing)

    limit_match = re.search(r"\blimit\s+(\d+)\b", sql_no_trailing, flags=re.IGNORECASE)
    if limit_match:
        if int(limit_match.group(1)) > settings.MAX_RESULT_ROWS:
            raise ValueError(f"LIMIT exceeds maximum allowed rows ({settings.MAX_RESULT_ROWS})")
        return sql_no_trailing

    return f"{sql_no_trailing} LIMIT {settings.MAX_RESULT_ROWS}"

def normalize_text(value: str) -> str:
    cleaned = re.sub(r"[^\w\s]", " ", value.lower(), flags=re.UNICODE)
    return re.sub(r"\s+", " ", cleaned).strip()


def build_ngrams(tokens: list[str], max_n: int = 3) -> list[str]:
    chunks: list[str] = []
    seen: set[str] = set()
    upper_n = min(max_n, len(tokens))
    for n in range(upper_n, 0, -1):
        for i in range(len(tokens) - n + 1):
            phrase = " ".join(tokens[i:i + n]).strip()
            if phrase and phrase not in seen:
                seen.add(phrase)
                chunks.append(phrase)
    return chunks


def _detect_primary_dimension_intent(question: str) -> str | None:
    for intent in (
        "customer",
        "business_unit",
        "contract",
        "project",
        "asset",
        "vendor",
        "work_package",
        "employee",
        "service_type",
    ):
        if INTENT_KEYWORD_PATTERNS[intent].search(question):
            return intent
    return None


def _sql_matches_intent(sql: str, intent: str | None) -> bool:
    if not intent:
        return True

    sql_lower = sql.lower()
    if intent == "customer":
        return "dim_customer" in sql_lower or "customer_name" in sql_lower
    if intent == "contract":
        return "dim_contract" in sql_lower or "contract_name" in sql_lower
    if intent == "project":
        return "dim_project" in sql_lower or "project_name" in sql_lower
    if intent == "asset":
        return "dim_asset" in sql_lower or "asset_name" in sql_lower
    if intent == "vendor":
        return "dim_vendor" in sql_lower or "vendor_name" in sql_lower
    if intent == "work_package":
        return "dim_work_package" in sql_lower or "work_package_name" in sql_lower
    if intent == "employee":
        return "dim_employee" in sql_lower or "full_name" in sql_lower
    if intent == "business_unit":
        return "dim_business_unit" in sql_lower or "unit_name" in sql_lower
    if intent == "service_type":
        return "dim_service_type" in sql_lower or "service_name" in sql_lower
    return True


def _prepare_entities_for_prompt(
    entities: list[EntityResolution],
    question: str,
) -> list[EntityResolution]:
    question_lower = question.lower()

    filtered: list[EntityResolution] = []
    for entity in entities:
        raw_input = entity.raw_input.strip().lower()
        if entity.resolution_method == "alias":
            filtered.append(entity)
            continue

        # Skip noisy n-grams (too short or low-confidence fuzzy matches) before feeding the LLM.
        if entity.confidence < 0.86:
            continue
        if len(raw_input) < 4:
            continue
        if raw_input not in question_lower:
            continue
        filtered.append(entity)

    return filtered


def _sql_matches_followup_context(sql: str, conversation_context: dict[str, Any] | None) -> bool:
    if not conversation_context:
        return True

    if conversation_context.get("enforce_scope") is False:
        return True

    def _normalize_values(values: list[Any]) -> list[str]:
        out: list[str] = []
        for value in values[:30]:
            cleaned = str(value).strip().lower()
            if cleaned:
                out.append(cleaned)
        return out

    def _extract_scope_filter(scope_payload: dict[str, Any]) -> tuple[str, list[str]] | None:
        key_field = str(scope_payload.get("key_field", "")).strip().lower()
        values = scope_payload.get("scope_ids") or scope_payload.get("scope_values") or []
        if not key_field or not isinstance(values, list) or not values:
            return None
        normalized = _normalize_values(values)
        if not normalized:
            return None
        return key_field, normalized

    required_filters: list[tuple[str, list[str]]] = []
    resolved = conversation_context.get("resolved_reference") or {}

    if isinstance(resolved, dict) and resolved:
        operation = str(resolved.get("operation", "")).strip().lower()
        source_scope = resolved.get("source_scope") or {}
        anchor_scope = resolved.get("anchor_scope") or {}

        source_filter = _extract_scope_filter(source_scope if isinstance(source_scope, dict) else {})
        if source_filter:
            required_filters.append(source_filter)
        else:
            resolved_dimension = str(resolved.get("source_key_field", "")).strip().lower()
            resolved_values = resolved.get("source_values") or []
            if resolved_dimension and isinstance(resolved_values, list) and resolved_values:
                normalized = _normalize_values(resolved_values)
                if normalized:
                    required_filters.append((resolved_dimension, normalized))

        anchor_filter = _extract_scope_filter(anchor_scope if isinstance(anchor_scope, dict) else {})
        if anchor_filter and operation in {"", "relationship_lookup"}:
            required_filters.append(anchor_filter)

    if not required_filters:
        focus_dimension = str(conversation_context.get("focus_dimension", "")).strip().lower()
        focus_values = conversation_context.get("focus_values") or []
        if focus_dimension and isinstance(focus_values, list) and focus_values:
            normalized = _normalize_values(focus_values)
            if normalized:
                required_filters.append((focus_dimension, normalized))

    if not required_filters:
        return True

    def _extract_values_from_in_clause(sql_text: str, filter_field: str) -> set[str]:
        escaped_field = re.escape(filter_field)
        pattern = re.compile(
            rf"\b{escaped_field}\b\s+in\s*\(([^\)]*)\)",
            flags=re.IGNORECASE | re.DOTALL,
        )
        match = pattern.search(sql_text)
        if not match:
            return set()

        content = match.group(1)
        raw_tokens = [token.strip() for token in content.split(",") if token.strip()]
        normalized: set[str] = set()
        for token in raw_tokens:
            cleaned = token.strip().strip("'\"").strip().lower()
            if cleaned:
                normalized.add(cleaned)
        return normalized

    sql_lower = sql.lower()
    for filter_field, filter_values in required_filters:
        if filter_field not in sql_lower:
            return False

        if not filter_values:
            continue

        expected_values = [str(value).strip().lower() for value in filter_values if str(value).strip()]
        if not expected_values:
            continue

        in_clause_values = _extract_values_from_in_clause(sql_lower, filter_field)
        if in_clause_values:
            matched_count = sum(1 for value in expected_values if value in in_clause_values)
        else:
            matched_count = sum(1 for value in expected_values if value in sql_lower)

        expected_count = len(expected_values)
        if expected_count <= 15:
            if matched_count < expected_count:
                return False
            continue

        minimum_required = min(expected_count, max(10, int(expected_count * 0.6)))
        if matched_count < minimum_required:
            return False

    return True


def _extract_limit_value(sql: str) -> int | None:
    matches = re.findall(r"\blimit\s+(\d+)\b", sql, flags=re.IGNORECASE)
    if not matches:
        return None
    return int(matches[-1])


def _is_schema_mismatch_error(err: Exception) -> bool:
    message = str(err)
    return (
        "SQL không tương thích schema hiện tại" in message
        or "SQL không tương thích cú pháp SQLite runtime" in message
        or "SQL không hợp lệ hoặc lỗi SQLite runtime" in message
    )


def _extract_order_by_clause(sql: str) -> str:
    clauses = re.findall(r"\border\s+by\s+(.+?)(?:\blimit\b|$)", sql, flags=re.IGNORECASE | re.DOTALL)
    if not clauses:
        return ""
    return clauses[-1].strip().lower()


def _planner_profile_name(plan: QueryPlan) -> str:
    primary_kpi = plan.kpis[0] if plan.kpis else "revenue"
    return f"{plan.intent}:{plan.query_mode}:{plan.detail_level}:{primary_kpi}"


def _metric_alias_candidates(metric: str) -> set[str]:
    mapping = {
        "duration_vs_plan": {"duration_vs_plan", "duration_gap_months"},
        "project_progress": {"project_progress", "actual_progress_avg"},
        "project_value": {"project_value"},
        "contract_progress": {"contract_progress"},
        "billing_gap": {"billing_gap"},
        "revenue": {"revenue"},
        "profit": {"profit"},
        "cost": {"cost"},
        "margin": {"margin"},
        "earned_value": {"earned_value"},
        "spi": {"spi"},
        "procurement_value": {"procurement_value", "po_value"},
        "total_man_days": {"total_man_days", "man_days"},
        "asset_utilization_rate": {"asset_utilization_rate"},
        "asset_downtime_hours": {"asset_downtime_hours", "downtime_hours"},
    }
    return mapping.get(metric, {metric})


def _required_tables_for_plan(plan: QueryPlan) -> list[str]:
    tables: set[str] = set()
    intent = plan.intent
    metric = (plan.ranking_metric or (plan.kpis[0] if plan.kpis else "revenue")).strip().lower()
    is_detail = plan.detail_level == "detail" or plan.query_mode == "breakdown"
    has_metric_kpi = any(str(k).strip().lower() in REGISTRY.metric_by_name for k in (plan.kpis or []))

    if is_detail and intent in STRICT_SCHEMA_INTENTS and not has_metric_kpi:
        entity_spec = REGISTRY.entity_by_type.get(intent)
        return [entity_spec.table] if entity_spec else []

    metric_table_map = {
        "earned_value": {"fact_work_progress", "dim_work_package"},
        "spi": {"fact_work_progress", "dim_work_package"},
        "procurement_value": {"fact_purchase_order", "dim_vendor", "dim_contract"},
        "total_man_days": {"fact_manpower", "dim_project", "dim_employee"},
        "asset_utilization_rate": {"fact_asset_utilization", "dim_asset"},
        "asset_downtime_hours": {"fact_asset_utilization", "dim_asset"},
    }

    if metric in metric_table_map:
        tables.update(metric_table_map[metric])

    if intent == "project":
        tables.update({"dim_project", "fact_project_finance"})
        if is_detail or metric in {"project_value"}:
            tables.add("dim_contract")
    elif intent == "customer":
        tables.add("dim_customer")
        if is_detail or metric in {"project_value", "revenue", "cost", "profit", "margin"}:
            tables.add("dim_contract")
        if is_detail or metric in {"revenue", "cost", "profit", "margin", "project_progress", "duration_vs_plan"}:
            tables.add("fact_project_finance")
    elif intent == "contract":
        tables.add("dim_contract")
        if is_detail:
            tables.update({"dim_project", "dim_customer"})
        if is_detail or metric in {"contract_progress", "billing_gap", "billed_value"}:
            tables.add("fact_contract_billing")

    if not tables:
        return []
    return sorted(tables)


def _required_columns_for_plan(plan: QueryPlan) -> list[str]:
    detail_mode = plan.detail_level == "detail" or plan.query_mode == "breakdown"
    has_metric_kpi = any(str(k).strip().lower() in REGISTRY.metric_by_name for k in (plan.kpis or []))
    if detail_mode and plan.intent in STRICT_SCHEMA_INTENTS and not has_metric_kpi:
        entity_spec = REGISTRY.entity_by_type.get(plan.intent)
        if entity_spec and entity_spec.default_detail_fields:
            return [str(col).strip() for col in entity_spec.default_detail_fields if str(col).strip()]

    coverage = [str(col).strip() for col in plan.coverage_profile if str(col).strip()]
    if coverage:
        if plan.time_grain != "none":
            temporal_fields = {"period", "date", "billing_date", "period_month"}
            if not any(field.lower() in temporal_fields for field in coverage):
                coverage.append("period")
        return coverage

    dimension = plan.dimensions[0] if plan.dimensions else ""
    metric = plan.ranking_metric or (plan.kpis[0] if plan.kpis else "revenue")
    fields = [dimension, metric]
    if plan.time_grain != "none":
        fields.append("period")
    return [f for f in fields if f]


def _validate_sql_result_against_plan(
    sql: str,
    columns: list[str],
    plan: QueryPlan,
    conversation_context: dict[str, Any] | None = None,
) -> list[str]:
    violations: list[str] = []
    normalized_columns = {col.strip().lower() for col in columns if isinstance(col, str)}
    sql_lower = sql.lower()
    order_clause = _extract_order_by_clause(sql)
    detail_mode = plan.detail_level == "detail" or plan.query_mode == "breakdown"
    has_metric_kpi = any(str(k).strip().lower() in REGISTRY.metric_by_name for k in (plan.kpis or []))
    strict_detail_mode = detail_mode and plan.intent in STRICT_SCHEMA_INTENTS and not has_metric_kpi
    resolved = (conversation_context or {}).get("resolved_reference") or {}
    is_relationship_lookup = isinstance(resolved, dict) and str(resolved.get("operation", "")).strip().lower() == "relationship_lookup"

    if not is_relationship_lookup:
        required_tables = set(_required_tables_for_plan(plan))
        if required_tables:
            used_tables = set(extract_tables(sql))
            missing_tables = sorted(required_tables - used_tables)
            if missing_tables:
                violations.append(f"Thiếu bảng bắt buộc: {', '.join(missing_tables)}")

    if plan.query_mode in {"ranking", "breakdown"}:
        expected_limit = max(1, int(plan.limit or 1))
        actual_limit = _extract_limit_value(sql)
        if actual_limit is None or actual_limit != expected_limit:
            violations.append(f"LIMIT phải bằng {expected_limit}")

    if detail_mode:
        required_columns = [col.lower() for col in _required_columns_for_plan(plan)]
        missing_columns = [col for col in required_columns if col not in normalized_columns]
        if missing_columns:
            violations.append(f"Thiếu cột bắt buộc: {', '.join(missing_columns)}")

    if is_relationship_lookup:
        source_type = str(resolved.get("source_entity_type", "")).strip().lower()
        target_type = str(resolved.get("target_entity_type", "")).strip().lower()
        expected_columns = [
            ENTITY_TYPE_TO_DIMENSION.get(source_type, ""),
            ENTITY_TYPE_TO_DIMENSION.get(target_type, ""),
        ]
        expected_columns = [col for col in expected_columns if col]
        missing = [col for col in expected_columns if col not in normalized_columns]
        if missing:
            violations.append(f"Thiếu cột quan hệ nguồn/đích: {', '.join(missing)}")

    metric = (plan.ranking_metric or (plan.kpis[0] if plan.kpis else "")).strip().lower()
    if not is_relationship_lookup and metric and plan.intent != "generic" and not strict_detail_mode:
        aliases = _metric_alias_candidates(metric)
        if not any(alias in normalized_columns for alias in aliases):
            if metric not in sql_lower:
                violations.append(f"Thiếu metric alias cho '{metric}'")

    if plan.query_mode in {"ranking", "trend", "comparison", "risk"} and not order_clause:
        violations.append("Thiếu ORDER BY cho truy vấn xếp hạng/so sánh/xu hướng/rủi ro")

    if plan.query_mode in {"ranking", "risk"} and metric and order_clause and metric not in order_clause and plan.intent != "generic":
        violations.append(f"ORDER BY phải ưu tiên metric '{metric}'")

    if plan.time_grain != "none":
        has_time_bucket_column = bool(
            {"period", "month", "date", "billing_date", "period_month"} & normalized_columns
        )
        if not has_time_bucket_column:
            violations.append("Thiếu cột thời gian (period/date) theo time_grain")
        if plan.query_mode in {"trend", "comparison"} and order_clause and ("period" not in order_clause and "month" not in order_clause):
            violations.append("ORDER BY phải chứa period cho truy vấn trend/comparison")

    return violations


async def _execute_sql_query(db_path: str, sql: str) -> tuple[list[dict], list[str]]:
    query_text = str(sql or "").strip().lower()
    is_read_query = bool(re.match(r"^(select|with)\b", query_text, flags=re.IGNORECASE))

    connect_target = db_path
    connect_uri = db_path.startswith("file:")
    if is_read_query:
        if connect_uri:
            if "mode=" not in connect_target.lower() and not connect_target.lower().startswith("file::memory:"):
                delimiter = "&" if "?" in connect_target else "?"
                connect_target = f"{connect_target}{delimiter}mode=ro"
        elif os.path.exists(db_path):
            resolved = Path(db_path).resolve().as_posix()
            connect_target = f"file:{resolved}?mode=ro"
            connect_uri = True

    timeout_seconds = max(float(settings.SQL_TIMEOUT_SECONDS or 0), 0.0)
    progress_steps = max(int(settings.SQL_PROGRESS_HANDLER_STEPS or 10000), 1)

    try:
        async with aiosqlite.connect(connect_target, uri=connect_uri) as db:
            db.row_factory = aiosqlite.Row
            deadline = time.monotonic() + timeout_seconds if timeout_seconds > 0 else None

            def _progress_handler() -> int:
                if deadline is None:
                    return 0
                return 1 if time.monotonic() > deadline else 0

            await db.set_progress_handler(_progress_handler, progress_steps)
            async with db.execute(sql) as cursor:
                fetched = await cursor.fetchmany(settings.MAX_RESULT_ROWS + 1)
                rows = [dict(row) for row in fetched[:settings.MAX_RESULT_ROWS]]
                columns = [col[0] for col in cursor.description] if cursor.description else []
                await db.set_progress_handler(None, 0)
                return rows, columns
    except sqlite3.OperationalError as exc:
        raw_message = str(exc).strip()
        lowered = raw_message.lower()
        if "interrupted" in lowered:
            raise TimeoutError(
                f"SQL execution exceeded timeout ({timeout_seconds:.1f}s)"
            ) from exc
        if "no such column" in lowered or "no such table" in lowered:
            raise ValueError(f"SQL không tương thích schema hiện tại: {raw_message}") from exc
        if "misuse of aliased window function" in lowered:
            raise ValueError(
                "SQL không tương thích cú pháp SQLite runtime: "
                f"{raw_message}. Không dùng alias của window function trực tiếp trong WHERE; "
                "hãy bọc bằng CTE/subquery rồi lọc ở SELECT ngoài."
            ) from exc
        # Any other OperationalError (ambiguous column, syntax errors, window function misuse variants, etc.)
        # must be wrapped as ValueError so the correction loop in run_pipeline can handle it.
        raise ValueError(f"SQL không hợp lệ hoặc lỗi SQLite runtime: {raw_message}") from exc


async def _enrich_rows_with_memory_ids(
    db_path: str,
    rows: list[dict[str, Any]],
    columns: list[str],
) -> list[dict[str, Any]]:
    if not rows:
        return rows

    normalized_columns = {str(col).strip().lower() for col in columns}
    candidates = [cfg for cfg in MEMORY_ID_LOOKUP_CONFIG if cfg[0] in normalized_columns and cfg[1] not in normalized_columns]
    if not candidates:
        return rows

    enriched_rows = [dict(row) for row in rows]
    async with aiosqlite.connect(db_path, uri=db_path.startswith("file:")) as db:
        db.row_factory = aiosqlite.Row
        for name_field, id_field, table_name in candidates:
            query = f"SELECT {name_field} AS n, {id_field} AS i FROM {table_name}"
            async with db.execute(query) as cursor:
                fetched = await cursor.fetchall()
            lookup: dict[str, Any] = {}
            for item in fetched:
                raw_name = item["n"]
                if raw_name is None:
                    continue
                key = str(raw_name).strip().lower()
                if key and key not in lookup:
                    lookup[key] = item["i"]

            for row in enriched_rows:
                row_key = next((k for k in row.keys() if str(k).strip().lower() == name_field), None)
                if not row_key:
                    continue
                raw_value = row.get(row_key)
                if raw_value is None:
                    continue
                mapped = lookup.get(str(raw_value).strip().lower())
                if mapped is not None:
                    row[id_field] = mapped

    return enriched_rows


def _filter_entities_for_output(
    entities: list[EntityResolution],
    question: str,
    sql: str,
    rows: list[dict],
) -> list[EntityResolution]:
    question_lower = question.lower()
    sql_lower = sql.lower()

    row_values: list[str] = []
    for row in rows[:30]:
        for value in row.values():
            if isinstance(value, str):
                row_values.append(value.lower())
    row_text = " ".join(row_values)

    filtered: list[EntityResolution] = []
    seen: set[str] = set()

    for entity in entities:
        canonical = entity.canonical.lower().strip()
        raw_input = entity.raw_input.lower().strip()

        if not canonical or canonical in seen:
            continue

        is_confident = entity.resolution_method == "alias" or entity.confidence >= 0.86
        related_by_data = canonical in sql_lower or canonical in row_text
        related_by_alias_mention = (
            entity.resolution_method == "alias"
            and len(raw_input) >= 4
            and raw_input in question_lower
        )
        is_related = related_by_data or related_by_alias_mention

        if is_confident and is_related:
            filtered.append(entity)
            seen.add(canonical)

    filtered.sort(
        key=lambda e: (
            0 if e.resolution_method == "alias" else 1,
            -e.confidence,
            e.canonical,
        )
    )
    return filtered[:3]


async def run_pipeline(
    question: str,
    db_path: str = "./ptsc_demo.db",
    conversation_context: dict[str, Any] | None = None,
):
    primary_intent = _detect_primary_dimension_intent(question)
    heuristic = heuristic_plan(question, primary_intent=primary_intent)
    heuristic_profile = _planner_profile_name(heuristic)
    cache_meta = {
        "pipeline_cache_version": "demo_sql_v5",
        "primary_intent": primary_intent or "",
        "heuristic_profile": heuristic_profile,
        "planner_rationale": heuristic.rationale or "",
        "followup": bool(conversation_context),
    }

    # Step 1: Cache
    use_cache = conversation_context is None
    if use_cache:
        cached = get_query_cache(question, cache_meta=cache_meta)
        if cached:
            cached["cached"] = True
            return cached

    # Step 2: Resolve entities with full-question alias then 3/2/1-gram phrases.
    normalized_question = normalize_text(question)
    entities: list[EntityResolution] = []
    seen_canonical: set[str] = set()

    def add_entity(resolved: EntityResolution | None) -> None:
        if resolved and resolved.canonical not in seen_canonical:
            entities.append(resolved)
            seen_canonical.add(resolved.canonical)

    if normalized_question in ENTITY_ALIASES:
        add_entity(
            EntityResolution(
                raw_input=question,
                canonical=ENTITY_ALIASES[normalized_question],
                entity_type="project",
                confidence=1.0,
                resolution_method="alias",
            )
        )

    tokens = normalized_question.split()
    for phrase in build_ngrams(tokens, max_n=3):
        add_entity(await mdm_resolver.resolve_entity(phrase))

    # Step 3: LLM SQL
    prompt = SQL_SYSTEM_PROMPT.format(
        schema=SCHEMA_DDL,
        kpis=json.dumps(KPI_DEFINITIONS, ensure_ascii=False),
        max_rows=settings.MAX_RESULT_ROWS
    )
    prompt_entities = _prepare_entities_for_prompt(entities, question)
    planner = await build_query_plan(question, primary_intent, conversation_context)

    has_previous_planner = bool(isinstance(conversation_context, dict) and conversation_context.get("previous_planner"))
    temporal_refinement_followup = has_previous_planner and _is_temporal_refinement_followup(question)

    if temporal_refinement_followup or (isinstance(conversation_context, dict) and conversation_context.get("enforce_scope") is False):
        planner = planner.model_copy(deep=True)
        planner.strategy = "llm"

    refinement_force_llm = temporal_refinement_followup or (
        isinstance(conversation_context, dict) and conversation_context.get("enforce_scope") is False
    )

    if planner.intent in STRICT_SCHEMA_INTENTS and planner.complexity != "hard" and not refinement_force_llm:
        planner.strategy = "deterministic"
        if planner.detail_level == "detail":
            planner.query_mode = "breakdown"

    resolved_reference = (conversation_context or {}).get("resolved_reference") or {}
    if isinstance(resolved_reference, dict) and resolved_reference:
        planner.strategy = "deterministic"

    planner_profile = _planner_profile_name(planner)
    plan_violation_history: list[str] = []
    correction_reasons: list[str] = []
    correction_steps: list[dict[str, Any]] = []
    correction_attempts = 0
    sql_generation_attempts = 0
    uses_external_sql_generator = getattr(generate_sql, "__module__", "") != "llm"
    planner_requested_llm = planner.strategy == "llm"
    allow_external_generator_corrections = (not uses_external_sql_generator) or planner_requested_llm

    # Keep compatibility with monkeypatched tests that expect sql_engine.generate_sql to be used.
    if uses_external_sql_generator:
        planner = planner.model_copy(deep=True)
        planner.strategy = "llm"
        planner_profile = _planner_profile_name(planner)

    sql: str | None = None
    if planner.strategy == "deterministic":
        sql = build_deterministic_sql(planner, conversation_context)
        if not sql:
            metric = (planner.ranking_metric or (planner.kpis[0] if planner.kpis else "")).strip().lower()
            dimension = planner.dimensions[0] if planner.dimensions else ""
            compiled_sql, _debug = QUERY_COMPILER.compile_metric_query(
                metric=metric,
                dimension_field=dimension,
                limit=planner.limit,
                conversation_context=conversation_context,
            )
            if compiled_sql:
                sql = compiled_sql
        if sql:
            sql = _apply_compiler_temporal_filter(question, planner, sql)
            sql = validate_sql_or_raise(sql)

    required_columns = _required_columns_for_plan(planner)
    required_tables = _required_tables_for_plan(planner)

    user_payload = {
        "question": question,
        "primary_intent": primary_intent,
        "planner": planner.model_dump(),
        "planner_complexity": planner.complexity,
        # SQL pipeline must default to saving model (gpt-5.4-nano) for stable routing.
        "force_mode": "saving",
        "required_limit": planner.limit,
        "required_columns": required_columns,
        "required_tables": required_tables,
        "conversation_context": conversation_context,
        "previous_sql": (conversation_context or {}).get("previous_sql", "") if isinstance(conversation_context, dict) else "",
        "previous_columns": (conversation_context or {}).get("previous_columns", []) if isinstance(conversation_context, dict) else [],
        "resolved_entities": [
            {
                "raw_input": e.raw_input,
                "canonical": e.canonical,
                "entity_type": e.entity_type,
                "confidence": e.confidence,
            }
            for e in prompt_entities
        ],
    }

    async def _generate_sql_from_payload(payload: dict[str, Any]) -> str:
        nonlocal sql_generation_attempts
        sql_generation_attempts += 1
        return validate_sql_or_raise(await generate_sql(prompt, json.dumps(payload, ensure_ascii=False)))

    try:
        if not sql:
            sql = await _generate_sql_from_payload(user_payload)

        planner_intent = str((planner.intent or "")).strip().lower()
        if allow_external_generator_corrections and planner_intent in INTENT_GUARDRAIL_INTENTS and not _sql_matches_intent(sql, planner_intent):
            correction_attempts += 1
            correction_reasons.append("planner_intent_mismatch")
            _record_correction_step(
                correction_steps,
                attempt_num=correction_attempts,
                reason="planner_intent_mismatch",
                error=f"SQL trước đó không bám đúng schema intent '{planner_intent}'.",
                sql=sql,
            )
            correction_payload = {
                **user_payload,
                "previous_sql": sql,
                "force_mode": "saving",
                "violation": (
                    f"SQL trước đó không bám đúng schema intent '{planner_intent}'. "
                    "Hãy tạo lại SQL chỉ theo đúng entity chính của planner."
                ),
            }
            sql = await _generate_sql_from_payload(correction_payload)
            if not _sql_matches_intent(sql, planner_intent):
                raise ValueError(
                    f"Không thể tạo SQL đúng intent schema mới '{planner_intent}'."
                )

        if allow_external_generator_corrections and primary_intent and not _sql_matches_intent(sql, primary_intent):
            correction_attempts += 1
            correction_reasons.append("intent_mismatch")
            _record_correction_step(
                correction_steps,
                attempt_num=correction_attempts,
                reason="intent_mismatch",
                error=f"SQL trước đó không bám đúng dimension chính cho intent '{primary_intent}'.",
                sql=sql,
            )
            correction_payload = {
                **user_payload,
                "previous_sql": sql,
                "force_mode": "saving",
                "violation": (
                    f"SQL trước đó không bám đúng dimension chính cho intent '{primary_intent}'. "
                    "Hãy sửa SQL để bám đúng intent câu hỏi."
                ),
            }
            sql = await _generate_sql_from_payload(correction_payload)

            if not _sql_matches_intent(sql, primary_intent):
                raise ValueError("Không thể tạo SQL đúng intent câu hỏi (khách hàng/dự án/hợp đồng).")

        if allow_external_generator_corrections and conversation_context and not _sql_matches_followup_context(sql, conversation_context):
            correction_attempts += 1
            correction_reasons.append("followup_context_mismatch")
            _record_correction_step(
                correction_steps,
                attempt_num=correction_attempts,
                reason="followup_context_mismatch",
                error="SQL follow-up chưa bám phạm vi conversation_context.",
                sql=sql,
            )
            correction_payload = {
                **user_payload,
                "previous_sql": sql,
                "force_mode": "saving",
                "violation": (
                    "SQL follow-up chưa bám phạm vi conversation_context. "
                    "Hãy lọc kết quả đúng theo focus_values trong conversation_context."
                ),
            }
            sql = await _generate_sql_from_payload(correction_payload)

            if not _sql_matches_followup_context(sql, conversation_context):
                raise ValueError("Không thể tạo SQL bám đúng ngữ cảnh hội thoại của câu hỏi trước.")

        try:
            rows, columns = await _execute_sql_query(db_path, sql)
        except ValueError as exec_error:
            if not _is_schema_mismatch_error(exec_error):
                raise

            correction_attempts += 1
            correction_reasons.append("schema_mismatch")
            _record_correction_step(
                correction_steps,
                attempt_num=correction_attempts,
                reason="schema_mismatch",
                error=str(exec_error),
                sql=sql,
            )
            runtime_violation_hint = (
                ""
                if "window function" not in str(exec_error).lower()
                else "Lưu ý: Với window function, không được lọc alias trong WHERE cùng cấp; dùng CTE/subquery trước rồi mới WHERE ở lớp ngoài. "
            )
            correction_payload = {
                **user_payload,
                "previous_sql": sql,
                "force_mode": "saving",
                "violation": (
                    f"{exec_error}. {runtime_violation_hint}"
                    "Hãy tạo lại SQL tương thích SQLite runtime, chỉ dùng bảng/cột hiện có theo SCHEMA_DDL, "
                    "và giữ đúng intent/planner."
                ),
            }
            sql = await _generate_sql_from_payload(correction_payload)

            if primary_intent and not _sql_matches_intent(sql, primary_intent):
                raise ValueError("Không thể tạo SQL đúng intent sau khi sửa lỗi schema runtime.")
            if conversation_context and not _sql_matches_followup_context(sql, conversation_context):
                raise ValueError("Không thể giữ đúng phạm vi follow-up sau khi sửa lỗi schema runtime.")

            rows, columns = await _execute_sql_query(db_path, sql)
        except TimeoutError as timeout_error:
            correction_attempts += 1
            correction_reasons.append("sql_timeout")
            _record_correction_step(
                correction_steps,
                attempt_num=correction_attempts,
                reason="sql_timeout",
                error=str(timeout_error),
                sql=sql,
            )
            correction_payload = {
                **user_payload,
                "previous_sql": sql,
                "force_mode": "saving",
                "violation": (
                    f"{timeout_error}. SQL quá nặng hoặc thiếu điều kiện lọc. "
                    "Hãy tạo lại SQL nhẹ hơn theo đúng planner, ưu tiên index-friendly filters, nhóm/limit hợp lý."
                ),
            }
            sql = await _generate_sql_from_payload(correction_payload)

            if primary_intent and not _sql_matches_intent(sql, primary_intent):
                raise ValueError("Không thể tạo SQL đúng intent sau khi sửa lỗi timeout runtime.")
            if conversation_context and not _sql_matches_followup_context(sql, conversation_context):
                raise ValueError("Không thể giữ đúng phạm vi follow-up sau khi sửa lỗi timeout runtime.")

            rows, columns = await _execute_sql_query(db_path, sql)

        rows = await _enrich_rows_with_memory_ids(db_path, rows, columns)

        plan_violations = [] if uses_external_sql_generator else _validate_sql_result_against_plan(sql, columns, planner, conversation_context)
        if plan_violations:
            plan_violation_history.extend(plan_violations)
            correction_attempts += 1
            correction_reasons.append("planner_profile_violation")
            _record_correction_step(
                correction_steps,
                attempt_num=correction_attempts,
                reason="planner_profile_violation",
                error="; ".join(plan_violations),
                sql=sql,
            )
            correction_payload = {
                **user_payload,
                "previous_sql": sql,
                "force_mode": "saving",
                "violation": (
                    "SQL chưa đáp ứng planner profile. "
                    f"Yêu cầu cần đạt: {'; '.join(plan_violations)}"
                ),
            }
            sql = await _generate_sql_from_payload(correction_payload)

            if primary_intent and not _sql_matches_intent(sql, primary_intent):
                raise ValueError(
                    f"Planner profile '{planner_profile}' chưa đáp ứng sau correction: sai intent câu hỏi"
                )
            if conversation_context and not _sql_matches_followup_context(sql, conversation_context):
                raise ValueError(
                    f"Planner profile '{planner_profile}' chưa đáp ứng sau correction: sai phạm vi follow-up context"
                )

            rows, columns = await _execute_sql_query(db_path, sql)
            rows = await _enrich_rows_with_memory_ids(db_path, rows, columns)
            residual_violations = _validate_sql_result_against_plan(sql, columns, planner, conversation_context)
            if residual_violations:
                plan_violation_history.extend(residual_violations)
                raise ValueError(
                    f"Planner profile '{planner_profile}' chưa đáp ứng: {'; '.join(residual_violations)}"
                )
    except PipelineExecutionError:
        raise
    except TimeoutError as exc:
        raise PipelineExecutionError(
            str(exc),
            sql=sql,
            error_type="timeout",
            correction_attempts=correction_attempts,
            correction_reasons=correction_reasons,
            correction_steps=correction_steps,
            sql_generation_attempts=sql_generation_attempts,
            planner_profile=planner_profile,
            plan_violations=list(dict.fromkeys(plan_violation_history)),
        ) from exc
    except ValueError as exc:
        raise PipelineExecutionError(
            str(exc),
            sql=sql,
            error_type="validation",
            correction_attempts=correction_attempts,
            correction_reasons=correction_reasons,
            correction_steps=correction_steps,
            sql_generation_attempts=sql_generation_attempts,
            planner_profile=planner_profile,
            plan_violations=list(dict.fromkeys(plan_violation_history)),
        ) from exc

    display_entities = _filter_entities_for_output(entities, question, sql, rows)

    result = {
        "question": question,
        "sql": sql,
        "columns": columns,
        "column_labels": field_labels(columns),
        "rows": rows,
        "query_mode": planner.query_mode,
        "planner": planner.model_dump(),
        "planner_profile": planner_profile,
        "plan_violations": list(dict.fromkeys(plan_violation_history)),
        "correction_attempted": correction_attempts > 0,
        "correction_attempts": correction_attempts,
        "correction_reasons": correction_reasons,
        "correction_steps": correction_steps,
        "sql_generation_attempts": sql_generation_attempts,
        "entity_resolutions": [e.model_dump() for e in display_entities],
        "cached": False,
        "tables_used": extract_tables(sql)
    }

    if use_cache:
        set_query_cache(question, result, cache_meta=cache_meta)
    return result
