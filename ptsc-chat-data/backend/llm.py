from openai import AsyncOpenAI
import json
import logging
import time
from datetime import datetime
from pathlib import Path
from config import settings

logger = logging.getLogger(__name__)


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
) -> None:
    entry = {
        "ts": datetime.utcnow().isoformat() + "Z",
        "kind": kind,
        "model": model,
        "temperature": temperature,
        "duration_ms": duration_ms,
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

async def generate_sql(system_prompt: str, user_prompt: str) -> str:
    started = time.perf_counter()
    try:
        response = await get_client().chat.completions.create(
            model=settings.MODEL,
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
            model=response.model or settings.MODEL,
            temperature=0.0,
            system_prompt=system_prompt,
            user_prompt=user_prompt,
            response_text=result,
            usage=usage,
            duration_ms=int((time.perf_counter() - started) * 1000),
        )
        return result
    except Exception as e:
        _log_llm_interaction(
            kind="sql",
            model=settings.MODEL,
            temperature=0.0,
            system_prompt=system_prompt,
            user_prompt=user_prompt,
            error=str(e),
            duration_ms=int((time.perf_counter() - started) * 1000),
        )
        logger.exception("LLM SQL generation failed")
        raise RuntimeError(f"LLM SQL generation failed: {e}")

async def generate_insight(system_prompt: str, user_prompt: str) -> dict:
    if not settings.OPENAI_API_KEY:
        return {"summary": "Thiếu API Key", "trends": [], "anomalies": [], "causes": [], "actions": [], "confidence": 0.0, "data_sources": []}
    started = time.perf_counter()
    try:
        response = await get_client().chat.completions.create(
            model=settings.MODEL,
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
            model=response.model or settings.MODEL,
            temperature=0.2,
            system_prompt=system_prompt,
            user_prompt=user_prompt,
            response_text=result,
            usage=usage,
            duration_ms=int((time.perf_counter() - started) * 1000),
        )

        return json.loads(result)
    except Exception as e:
        _log_llm_interaction(
            kind="insight",
            model=settings.MODEL,
            temperature=0.2,
            system_prompt=system_prompt,
            user_prompt=user_prompt,
            error=str(e),
            duration_ms=int((time.perf_counter() - started) * 1000),
        )
        logger.exception("LLM insight generation failed")
        return {
            "summary": "Không thể phân tích dữ liệu",
            "trends": [], "anomalies": [], "causes": [],
            "actions": [], "confidence": 0.0, "data_sources": []
        }
