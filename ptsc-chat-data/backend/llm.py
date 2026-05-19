from openai import AsyncOpenAI
import json
import logging
import time
import re
from datetime import datetime, timezone
from pathlib import Path
from typing import TypeVar

from pydantic import BaseModel, ValidationError

from config import settings
from observability import record_llm_usage
from pii import mask as _pii_mask

logger = logging.getLogger(__name__)
T = TypeVar("T", bound=BaseModel)

SIMPLE_QUERY_PATTERN = re.compile(
    r"(top\s*\d+|liệt\s*kê|danh\s*sách|bao\s*nhiêu|nào\?|hợp\s*đồng\s*nào|khách\s*hàng\s*nào|dự\s*án\s*nào)",
    flags=re.IGNORECASE,
)
COMPLEX_QUERY_PATTERN = re.compile(
    r"(so\s*sánh|xu\s*hướng|theo\s*tháng|theo\s*quý|theo\s*năm|nguyên\s*nhân|rủi\s*ro|dự\s*báo|kịch\s*bản|phân\s*tích\s*chi\s*tiết|drill\s*down)",
    flags=re.IGNORECASE,
)


def get_client() -> AsyncOpenAI:
    if not settings.OPENAI_API_KEY:
        raise ValueError("OPENAI_API_KEY is not set.")
    return AsyncOpenAI(api_key=settings.OPENAI_API_KEY)


def _truncate(text: str) -> str:
    limit = max(settings.LLM_LOG_MAX_CHARS, 200)
    if len(text) <= limit:
        return text
    return f"{text[:limit]}... [truncated {len(text) - limit} chars]"


def _write_llm_log(entry: dict) -> None:
    path = Path(settings.LLM_LOG_FILE)
    if not path.is_absolute():
        path = Path(__file__).resolve().parent.parent / path
    path.parent.mkdir(parents=True, exist_ok=True)

    with path.open("a", encoding="utf-8") as f:
        f.write(json.dumps(entry, ensure_ascii=False) + "\n")


def _log_llm_interaction(
    *,
    kind: str,
    model: str,
    temperature: float,
    system_prompt: str,
    user_prompt: str,
    response_text: str = "",
    usage: dict | None = None,
    duration_ms: int | None = None,
    error: str | None = None,
    work_mode: str = "standard",
) -> None:
    entry = {
        "ts": datetime.now(timezone.utc).isoformat().replace("+00:00", "Z"),
        "kind": kind,
        "model": model,
        "temperature": temperature,
        "duration_ms": duration_ms,
        "work_mode": work_mode,
        "request": {
            "system_prompt": _truncate(system_prompt),
            "user_prompt": _truncate(user_prompt),
        },
        "response": _truncate(response_text),
        "usage": usage or {},
        "error": error,
    }

    try:
        _write_llm_log(entry)
    except Exception:
        logger.exception("Failed to write LLM interaction log")

    try:
        record_llm_usage(
            kind=kind,
            model=model,
            usage=usage or {},
            duration_ms=duration_ms,
        )
    except Exception:
        logger.exception("Failed to record observability metrics for LLM call")


def _extract_question_from_user_prompt(user_prompt: str) -> str:
    text = (user_prompt or "").strip()
    if not text:
        return ""

    try:
        payload = json.loads(text)
        if isinstance(payload, dict):
            # Query payload used by sql_engine
            question = payload.get("question")
            if isinstance(question, str):
                return question.strip()

            # Prompt payload used by insight/chart generation
            raw_prompt = payload.get("prompt")
            if isinstance(raw_prompt, str):
                marker_match = re.search(r"CÂU\s*HỎI\s*:\s*(.+)", raw_prompt, flags=re.IGNORECASE)
                if marker_match:
                    return marker_match.group(1).strip()
    except Exception:
        pass

    marker_match = re.search(r"CÂU\s*HỎI\s*:\s*(.+)", text, flags=re.IGNORECASE)
    if marker_match:
        return marker_match.group(1).strip()

    return text


def _extract_payload(user_prompt: str) -> dict:
    text = (user_prompt or "").strip()
    if not text:
        return {}
    try:
        payload = json.loads(text)
        return payload if isinstance(payload, dict) else {}
    except Exception:
        return {}


def _infer_work_mode(user_prompt: str) -> str:
    payload = _extract_payload(user_prompt)
    forced_mode = str(payload.get("force_mode", "")).strip().lower()
    if forced_mode in {"saving", "standard"}:
        return forced_mode

    if str(payload.get("planner_complexity", "")).strip().lower() == "hard":
        return "standard"

    if bool(payload.get("hard_reasoning", False)):
        return "standard"

    question = _extract_question_from_user_prompt(user_prompt)
    if not question:
        return "standard"

    normalized = re.sub(r"\s+", " ", question.strip().lower())
    token_count = len(normalized.split())

    if COMPLEX_QUERY_PATTERN.search(normalized):
        return "standard"

    if SIMPLE_QUERY_PATTERN.search(normalized) and token_count <= 12:
        return "saving"

    if token_count <= 6:
        return "saving"

    return "standard"


def _resolve_work_mode(user_prompt: str, force_mode: str | None = None) -> str:
    if force_mode in {"saving", "standard"}:
        return force_mode
    return _infer_work_mode(user_prompt)


def _select_model(user_prompt: str, force_mode: str | None = None) -> tuple[str, str]:
    work_mode = _resolve_work_mode(user_prompt, force_mode=force_mode)
    if work_mode == "saving":
        return settings.SAVING_MODEL, work_mode
    return settings.MODEL, work_mode


def _select_model_for_kind(kind: str, user_prompt: str, force_mode: str | None = None) -> tuple[str, str]:
    selected_model, work_mode = _select_model(user_prompt, force_mode=force_mode)
    normalized_kind = str(kind or "").strip().lower()
    payload = _extract_payload(user_prompt)
    complexity = str(payload.get("planner_complexity", "")).strip().lower()
    hard_reasoning = bool(payload.get("hard_reasoning", False)) or complexity == "hard"

    if normalized_kind in {"planner", "intent", "request_intent"}:
        return settings.INTENT_MODEL or selected_model, work_mode
    if normalized_kind == "sql":
        if hard_reasoning:
            return settings.REASONING_MODEL or selected_model, "standard"
        return settings.SQL_MODEL or selected_model, work_mode
    if hard_reasoning:
        return settings.REASONING_MODEL or selected_model, "standard"
    return selected_model, work_mode


def _make_strict_schema(schema: dict) -> dict:
    """Recursively add additionalProperties=false and ensure all properties are
    listed in required — both required by OpenAI strict=True function calling."""
    schema = dict(schema)
    if schema.get("type") == "object" or "properties" in schema:
        schema["additionalProperties"] = False
        if "properties" in schema:
            schema["properties"] = {
                k: _make_strict_schema(v)
                for k, v in schema["properties"].items()
            }
            schema["required"] = list(schema["properties"].keys())
    if "items" in schema:
        schema["items"] = _make_strict_schema(schema["items"])
    for key in ("$defs", "definitions"):
        if key in schema:
            schema[key] = {k: _make_strict_schema(v) for k, v in schema[key].items()}
    for key in ("anyOf", "allOf", "oneOf"):
        if key in schema:
            schema[key] = [_make_strict_schema(s) for s in schema[key]]
    return schema


def _function_tool_for_model(model_type: type[BaseModel], name: str) -> dict:
    return {
        "type": "function",
        "function": {
            "name": name,
            "strict": True,
            "parameters": _make_strict_schema(model_type.model_json_schema()),
        },
    }


async def generate_structured_output(
    *,
    kind: str,
    system_prompt: str,
    user_prompt: str,
    model_type: type[T],
    temperature: float,
    schema_name: str,
    force_mode: str | None = None,
    force_model: str | None = None,
) -> T:
    # NĐ13 / P3: strip PII from user question before it leaves the system
    user_prompt = _pii_mask(user_prompt)
    started = time.perf_counter()
    selected_model, work_mode = _select_model_for_kind(kind, user_prompt, force_mode=force_mode)
    if force_model:
        selected_model = force_model

    last_response_text = ""
    try:
        response = await get_client().chat.completions.create(
            model=selected_model,
            temperature=temperature,
            tools=[_function_tool_for_model(model_type, schema_name)],
            tool_choice={"type": "function", "function": {"name": schema_name}},
            messages=[
                {"role": "system", "content": system_prompt},
                {"role": "user", "content": user_prompt},
            ],
            timeout=settings.SQL_TIMEOUT_SECONDS,
        )

        message = response.choices[0].message
        tool_calls = message.tool_calls or []
        if not tool_calls:
            raise RuntimeError(f"Structured output function call missing for kind={kind}")

        function_call = tool_calls[0].function
        if not function_call or not function_call.arguments:
            raise RuntimeError(f"Structured output arguments missing for kind={kind}")

        last_response_text = function_call.arguments.strip()
        usage = response.usage.model_dump() if response.usage else {}
        _log_llm_interaction(
            kind=kind,
            model=response.model or selected_model,
            temperature=temperature,
            system_prompt=system_prompt,
            user_prompt=user_prompt,
            response_text=last_response_text,
            usage=usage,
            duration_ms=int((time.perf_counter() - started) * 1000),
            work_mode=work_mode,
        )

        payload = json.loads(last_response_text)
        return model_type.model_validate(payload)
    except (ValidationError, json.JSONDecodeError, RuntimeError) as e:
        _log_llm_interaction(
            kind=kind,
            model=selected_model,
            temperature=temperature,
            system_prompt=system_prompt,
            user_prompt=user_prompt,
            response_text=last_response_text,
            error=str(e),
            duration_ms=int((time.perf_counter() - started) * 1000),
            work_mode=work_mode,
        )
        raise RuntimeError(f"Structured output validation failed for kind={kind}: {e}")
    except Exception as e:
        _log_llm_interaction(
            kind=kind,
            model=selected_model,
            temperature=temperature,
            system_prompt=system_prompt,
            user_prompt=user_prompt,
            response_text=last_response_text,
            error=str(e),
            duration_ms=int((time.perf_counter() - started) * 1000),
            work_mode=work_mode,
        )
        raise RuntimeError(f"Structured output call failed for kind={kind}: {e}")

async def generate_sql(system_prompt: str, user_prompt: str) -> str:
    # NĐ13 / P3: strip PII from user question before it leaves the system
    user_prompt = _pii_mask(user_prompt)
    started = time.perf_counter()
    selected_model, work_mode = _select_model_for_kind("sql", user_prompt)
    try:
        response = await get_client().chat.completions.create(
            model=selected_model,
            temperature=0.0,
            messages=[
                {"role": "system", "content": system_prompt},
                {"role": "user", "content": user_prompt}
            ],
            timeout=settings.SQL_TIMEOUT_SECONDS
        )
        result = (response.choices[0].message.content or "").strip()
        if "```sql" in result:
            result = result.split("```sql")[1].split("```")[0].strip()
        elif "```" in result:
            result = result.split("```")[1].strip()

        usage = response.usage.model_dump() if response.usage else {}
        _log_llm_interaction(
            kind="sql",
            model=response.model or selected_model,
            temperature=0.0,
            system_prompt=system_prompt,
            user_prompt=user_prompt,
            response_text=result,
            usage=usage,
            duration_ms=int((time.perf_counter() - started) * 1000),
            work_mode=work_mode,
        )
        return result
    except Exception as e:
        _log_llm_interaction(
            kind="sql",
            model=selected_model,
            temperature=0.0,
            system_prompt=system_prompt,
            user_prompt=user_prompt,
            error=str(e),
            duration_ms=int((time.perf_counter() - started) * 1000),
            work_mode=work_mode,
        )
        logger.exception("LLM SQL generation failed")
        raise RuntimeError(f"LLM SQL generation failed: {e}")

async def generate_insight(system_prompt: str, user_prompt: str, force_mode: str | None = None) -> dict:
    if not settings.OPENAI_API_KEY:
        return {"summary": "Thiếu API Key", "trends": [], "anomalies": [], "causes": [], "actions": [], "confidence": 0.0, "data_sources": []}
    # NĐ13 / P3: strip PII from user question before it leaves the system
    user_prompt = _pii_mask(user_prompt)
    started = time.perf_counter()
    selected_model, work_mode = _select_model_for_kind("insight", user_prompt, force_mode=force_mode)
    try:
        response = await get_client().chat.completions.create(
            model=selected_model,
            temperature=0.2,
            messages=[
                {"role": "system", "content": system_prompt},
                {"role": "user", "content": user_prompt}
            ],
            timeout=settings.SQL_TIMEOUT_SECONDS
        )
        result = (response.choices[0].message.content or "").strip()
        if result and "```json" in result:
            result = result.split("```json")[1].split("```")[0].strip()
        elif result and "```" in result:
            result = result.split("```")[1].strip()

        usage = response.usage.model_dump() if response.usage else {}
        _log_llm_interaction(
            kind="insight",
            model=response.model or selected_model,
            temperature=0.2,
            system_prompt=system_prompt,
            user_prompt=user_prompt,
            response_text=result,
            usage=usage,
            duration_ms=int((time.perf_counter() - started) * 1000),
            work_mode=work_mode,
        )

        return json.loads(result)
    except Exception as e:
        _log_llm_interaction(
            kind="insight",
            model=selected_model,
            temperature=0.2,
            system_prompt=system_prompt,
            user_prompt=user_prompt,
            error=str(e),
            duration_ms=int((time.perf_counter() - started) * 1000),
            work_mode=work_mode,
        )
        logger.exception("LLM insight generation failed")
        return {
            "summary": "Không thể phân tích dữ liệu",
            "trends": [], "anomalies": [], "causes": [],
            "actions": [], "confidence": 0.0, "data_sources": []
        }
