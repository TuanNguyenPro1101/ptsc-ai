from openai import AsyncOpenAI, OpenAI
import json
import logging
import time
import re
from datetime import datetime, timezone
from pathlib import Path
from typing import Any, TypeVar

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


def get_sync_client() -> OpenAI:
    if not settings.OPENAI_API_KEY:
        raise ValueError("OPENAI_API_KEY is not set.")
    return OpenAI(api_key=settings.OPENAI_API_KEY)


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


def _field(obj: Any, name: str, default: Any = None) -> Any:
    if isinstance(obj, dict):
        return obj.get(name, default)
    return getattr(obj, name, default)


def _normalize_usage(usage: Any) -> dict:
    if usage is None:
        return {}

    if isinstance(usage, dict):
        payload = dict(usage)
    elif hasattr(usage, "model_dump"):
        payload = usage.model_dump()
    else:
        payload = {}

    if not payload:
        return {}

    input_tokens = int(payload.get("input_tokens", payload.get("prompt_tokens", 0)) or 0)
    output_tokens = int(payload.get("output_tokens", payload.get("completion_tokens", 0)) or 0)
    total_tokens = int(payload.get("total_tokens", input_tokens + output_tokens) or 0)
    details = payload.get("input_tokens_details") or payload.get("prompt_tokens_details") or {}
    if not isinstance(details, dict):
        details = {}

    cached_tokens_raw = details.get("cached_tokens", payload.get("cached_prompt_tokens", 0))
    try:
        cached_tokens = max(int(cached_tokens_raw or 0), 0)
    except (TypeError, ValueError):
        cached_tokens = 0

    normalized = dict(payload)
    normalized["prompt_tokens"] = input_tokens
    normalized["completion_tokens"] = output_tokens
    normalized["total_tokens"] = total_tokens
    if details or cached_tokens:
        normalized["prompt_tokens_details"] = {
            **details,
            "cached_tokens": cached_tokens,
        }
    return normalized


def _build_response_input(system_prompt: str, user_prompt: str) -> list[dict[str, str]]:
    items: list[dict[str, str]] = []
    if system_prompt:
        items.append({"role": "system", "content": system_prompt})
    items.append({"role": "user", "content": user_prompt})
    return items


def _extract_response_text(response: Any) -> str:
    direct_text = _field(response, "output_text", "")
    if isinstance(direct_text, str) and direct_text.strip():
        return direct_text.strip()

    parts: list[str] = []
    for item in _field(response, "output", []) or []:
        if _field(item, "type", "") != "message":
            continue
        for chunk in _field(item, "content", []) or []:
            chunk_type = _field(chunk, "type", "")
            if chunk_type == "output_text":
                text = str(_field(chunk, "text", "") or "").strip()
                if text:
                    parts.append(text)
            elif chunk_type == "refusal":
                refusal = str(_field(chunk, "refusal", "") or "").strip()
                if refusal:
                    parts.append(refusal)

    return "".join(parts).strip()


def _resolve_model_and_mode(
    *,
    kind: str,
    user_prompt: str,
    force_mode: str | None = None,
    force_model: str | None = None,
) -> tuple[str, str]:
    selected_model, work_mode = _select_model_for_kind(kind, user_prompt, force_mode=force_mode)
    if force_model:
        selected_model = force_model
    return selected_model, work_mode


def _build_response_kwargs(
    *,
    model: str,
    system_prompt: str,
    user_prompt: str,
    temperature: float,
    timeout: float | None,
    max_output_tokens: int | None = None,
) -> dict[str, Any]:
    kwargs: dict[str, Any] = {
        "model": model,
        "input": _build_response_input(system_prompt, user_prompt),
        "temperature": temperature,
        "timeout": timeout or settings.SQL_TIMEOUT_SECONDS,
        # W3a note: OpenAI prompt caching is AUTOMATIC for stable prefixes >1024
        # tokens — it needs no flag. The SQL/insight system prompt (schema+KPIs,
        # ~2-4k tokens, identical per template) already benefits; verify via
        # cached_tokens in _normalize_usage. `store=True` was dropped here: it
        # controls OpenAI's 30-day RESPONSE retention (tenant data), not caching,
        # and is a separate data-governance decision (see CTO review of W3).
    }
    if max_output_tokens is not None:
        kwargs["max_output_tokens"] = max(int(max_output_tokens), 1)
    return kwargs


async def _responses_text_create(
    *,
    model: str,
    system_prompt: str,
    user_prompt: str,
    temperature: float,
    timeout: float | None,
    max_output_tokens: int | None = None,
) -> tuple[str, str, dict]:
    response = await get_client().responses.create(
        **_build_response_kwargs(
            model=model,
            system_prompt=system_prompt,
            user_prompt=user_prompt,
            temperature=temperature,
            timeout=timeout,
            max_output_tokens=max_output_tokens,
        )
    )
    return (
        _extract_response_text(response),
        _field(response, "model", model) or model,
        _normalize_usage(_field(response, "usage")),
    )


def _responses_text_create_sync(
    *,
    model: str,
    system_prompt: str,
    user_prompt: str,
    temperature: float,
    timeout: float | None,
    max_output_tokens: int | None = None,
) -> tuple[str, str, dict]:
    response = get_sync_client().responses.create(
        **_build_response_kwargs(
            model=model,
            system_prompt=system_prompt,
            user_prompt=user_prompt,
            temperature=temperature,
            timeout=timeout,
            max_output_tokens=max_output_tokens,
        )
    )
    return (
        _extract_response_text(response),
        _field(response, "model", model) or model,
        _normalize_usage(_field(response, "usage")),
    )


async def _responses_parse(
    *,
    model: str,
    system_prompt: str,
    user_prompt: str,
    model_type: type[T],
    temperature: float,
    timeout: float | None,
) -> tuple[T, str, dict, str]:
    response = await get_client().responses.parse(
        **_build_response_kwargs(
            model=model,
            system_prompt=system_prompt,
            user_prompt=user_prompt,
            temperature=temperature,
            timeout=timeout,
        ),
        text_format=model_type,
    )

    parsed = _field(response, "output_parsed")
    if parsed is None:
        raise RuntimeError("Structured output parse result missing")

    if isinstance(parsed, model_type):
        value = parsed
    elif isinstance(parsed, dict):
        value = model_type.model_validate(parsed)
    elif hasattr(parsed, "model_dump"):
        value = model_type.model_validate(parsed.model_dump())
    else:
        value = model_type.model_validate(parsed)

    response_text = _extract_response_text(response)
    if not response_text:
        response_text = json.dumps(value.model_dump(), ensure_ascii=False)

    return (
        value,
        _field(response, "model", model) or model,
        _normalize_usage(_field(response, "usage")),
        response_text,
    )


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
    selected_model, work_mode = _resolve_model_and_mode(
        kind=kind,
        user_prompt=user_prompt,
        force_mode=force_mode,
        force_model=force_model,
    )

    last_response_text = ""
    try:
        value, response_model, usage, last_response_text = await _responses_parse(
            model=selected_model,
            system_prompt=system_prompt,
            user_prompt=user_prompt,
            model_type=model_type,
            temperature=temperature,
            timeout=settings.SQL_TIMEOUT_SECONDS,
        )
        _log_llm_interaction(
            kind=kind,
            model=response_model,
            temperature=temperature,
            system_prompt=system_prompt,
            user_prompt=user_prompt,
            response_text=last_response_text,
            usage=usage,
            duration_ms=int((time.perf_counter() - started) * 1000),
            work_mode=work_mode,
        )
        return value
    except (ValidationError, RuntimeError) as e:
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
    selected_model, work_mode = _resolve_model_and_mode(kind="sql", user_prompt=user_prompt)
    try:
        result, response_model, usage = await _responses_text_create(
            model=selected_model,
            system_prompt=system_prompt,
            user_prompt=user_prompt,
            temperature=0.0,
            timeout=settings.SQL_TIMEOUT_SECONDS,
        )
        if "```sql" in result:
            result = result.split("```sql")[1].split("```")[0].strip()
        elif "```" in result:
            result = result.split("```")[1].strip()

        _log_llm_interaction(
            kind="sql",
            model=response_model,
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
    selected_model, work_mode = _resolve_model_and_mode(
        kind="insight",
        user_prompt=user_prompt,
        force_mode=force_mode,
    )
    try:
        result, response_model, usage = await _responses_text_create(
            model=selected_model,
            system_prompt=system_prompt,
            user_prompt=user_prompt,
            temperature=0.2,
            timeout=settings.SQL_TIMEOUT_SECONDS,
        )
        if result and "```json" in result:
            result = result.split("```json")[1].split("```")[0].strip()
        elif result and "```" in result:
            result = result.split("```")[1].strip()

        _log_llm_interaction(
            kind="insight",
            model=response_model,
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


def generate_text_sync(
    *,
    kind: str,
    system_prompt: str,
    user_prompt: str,
    temperature: float,
    force_mode: str | None = None,
    force_model: str | None = None,
    max_output_tokens: int | None = None,
    timeout: float | None = None,
) -> str:
    started = time.perf_counter()
    selected_model, work_mode = _resolve_model_and_mode(
        kind=kind,
        user_prompt=user_prompt,
        force_mode=force_mode,
        force_model=force_model,
    )
    response_text = ""
    try:
        response_text, response_model, usage = _responses_text_create_sync(
            model=selected_model,
            system_prompt=system_prompt,
            user_prompt=user_prompt,
            temperature=temperature,
            timeout=timeout or settings.SQL_TIMEOUT_SECONDS,
            max_output_tokens=max_output_tokens,
        )
        _log_llm_interaction(
            kind=kind,
            model=response_model,
            temperature=temperature,
            system_prompt=system_prompt,
            user_prompt=user_prompt,
            response_text=response_text,
            usage=usage,
            duration_ms=int((time.perf_counter() - started) * 1000),
            work_mode=work_mode,
        )
        return response_text
    except Exception as e:
        _log_llm_interaction(
            kind=kind,
            model=selected_model,
            temperature=temperature,
            system_prompt=system_prompt,
            user_prompt=user_prompt,
            response_text=response_text,
            error=str(e),
            duration_ms=int((time.perf_counter() - started) * 1000),
            work_mode=work_mode,
        )
        raise RuntimeError(f"LLM text generation failed for kind={kind}: {e}")
