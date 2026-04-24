from mdm import mdm_resolver, ENTITY_ALIASES
from schemas import EntityResolution
from cache import get_query_cache, set_query_cache
from llm import generate_sql
from semantic import KPI_DEFINITIONS, SCHEMA_DDL, ALLOWED_TABLES
from config import settings
import aiosqlite
import re
import json
from typing import Any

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
- KHÔNG thay thế dimension chính bằng dimension khác (ví dụ hỏi khách hàng nhưng trả project_name).

Quy tắc ngữ cảnh hội thoại (conversation_context):
- Nếu payload có conversation_context với focus_dimension và focus_values, coi đây là phạm vi bắt buộc của câu hỏi follow-up.
- SQL follow-up PHẢI lọc theo focus_values (ví dụ dùng WHERE <focus_dimension> IN (...)) thay vì mở rộng toàn bộ dữ liệu.
- Khi user nói "các ... này" hoặc "như trên", ưu tiên phạm vi conversation_context hơn mọi suy diễn khác.
"""

INTENT_KEYWORD_PATTERNS = {
        "customer": re.compile(r"(khách\s*hàng|khach\s*hang|customer)", flags=re.IGNORECASE),
        "contract": re.compile(r"(hợp\s*đồng|hop\s*dong|contract)", flags=re.IGNORECASE),
        "project": re.compile(r"(dự\s*án|du\s*an|project)", flags=re.IGNORECASE),
}

def extract_tables(sql: str) -> list[str]:
    tables = re.findall(r"\b(?:from|join)\s+([a-zA-Z_][a-zA-Z0-9_]*)", sql, flags=re.IGNORECASE)
    return sorted({t.lower() for t in tables})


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
    allowed = {t.lower() for t in ALLOWED_TABLES}
    disallowed_tables = [t for t in used_tables if t not in allowed]
    if disallowed_tables:
        raise ValueError(f"Disallowed table access: {', '.join(disallowed_tables)}")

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
    for intent in ("customer", "contract", "project"):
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

    focus_dimension = str(conversation_context.get("focus_dimension", "")).strip().lower()
    focus_values = conversation_context.get("focus_values") or []
    if not focus_dimension or not isinstance(focus_values, list) or not focus_values:
        return True

    sql_lower = sql.lower()
    if focus_dimension not in sql_lower:
        return False

    string_values = [str(value).strip().lower() for value in focus_values if str(value).strip()]
    if not string_values:
        return True

    return any(value in sql_lower for value in string_values[:5])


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
    # Step 1: Cache
    use_cache = conversation_context is None
    if use_cache:
        cached = get_query_cache(question)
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
    primary_intent = _detect_primary_dimension_intent(question)

    user_payload = {
        "question": question,
        "primary_intent": primary_intent,
        "conversation_context": conversation_context,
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

    sql = validate_sql_or_raise(await generate_sql(prompt, json.dumps(user_payload, ensure_ascii=False)))

    if primary_intent and not _sql_matches_intent(sql, primary_intent):
        correction_payload = {
            **user_payload,
            "previous_sql": sql,
            "violation": (
                f"SQL trước đó không bám đúng dimension chính cho intent '{primary_intent}'. "
                "Hãy sửa SQL để bám đúng intent câu hỏi."
            ),
        }
        sql = validate_sql_or_raise(await generate_sql(prompt, json.dumps(correction_payload, ensure_ascii=False)))

        if not _sql_matches_intent(sql, primary_intent):
            raise ValueError("Không thể tạo SQL đúng intent câu hỏi (khách hàng/dự án/hợp đồng).")

    if conversation_context and not _sql_matches_followup_context(sql, conversation_context):
        correction_payload = {
            **user_payload,
            "previous_sql": sql,
            "violation": (
                "SQL follow-up chưa bám phạm vi conversation_context. "
                "Hãy lọc kết quả đúng theo focus_values trong conversation_context."
            ),
        }
        sql = validate_sql_or_raise(await generate_sql(prompt, json.dumps(correction_payload, ensure_ascii=False)))

        if not _sql_matches_followup_context(sql, conversation_context):
            raise ValueError("Không thể tạo SQL bám đúng ngữ cảnh hội thoại của câu hỏi trước.")

    # Step 4: Execute
    async with aiosqlite.connect(db_path, uri=db_path.startswith("file:")) as db:
        db.row_factory = aiosqlite.Row
        async with db.execute(sql) as cursor:
            fetched = await cursor.fetchmany(settings.MAX_RESULT_ROWS + 1)
            rows = [dict(row) for row in fetched[:settings.MAX_RESULT_ROWS]]
            columns = [col[0] for col in cursor.description] if cursor.description else []

    display_entities = _filter_entities_for_output(entities, question, sql, rows)

    result = {
        "question": question,
        "sql": sql,
        "columns": columns,
        "rows": rows,
        "entity_resolutions": [e.model_dump() for e in display_entities],
        "cached": False,
        "tables_used": extract_tables(sql)
    }

    if use_cache:
        set_query_cache(question, result)
    return result
