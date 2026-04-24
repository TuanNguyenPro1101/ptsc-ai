from openai import AsyncOpenAI
import json
import logging
import time
import re
from datetime import datetime
from pathlib import Path
from config import settings

logger = logging.getLogger(__name__)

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
        "ts": datetime.utcnow().isoformat() + "Z",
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


def _extract_question_from_user_prompt(user_prompt: str) -> str:
    text = (user_prompt or "").strip()
    if not text:
        return ""

    try:
        payload = json.loads(text)
        if isinstance(payload, dict):
            question = payload.get("question")
            if isinstance(question, str):
                return question.strip()
    except Exception:
        pass

    marker_match = re.search(r"CÂU\s*HỎI\s*:\s*(.+)", text, flags=re.IGNORECASE)
    if marker_match:
        return marker_match.group(1).strip()

    return text


def _infer_work_mode(user_prompt: str) -> str:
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


def _select_model(user_prompt: str) -> tuple[str, str]:
    work_mode = _infer_work_mode(user_prompt)
    if work_mode == "saving":
        return settings.SAVING_MODEL, work_mode
    return settings.MODEL, work_mode

async def generate_sql(system_prompt: str, user_prompt: str) -> str:
    started = time.perf_counter()
    selected_model, work_mode = _select_model(user_prompt)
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

async def generate_insight(system_prompt: str, user_prompt: str) -> dict:
    if not settings.OPENAI_API_KEY:
        return {"summary": "Thiếu API Key", "trends": [], "anomalies": [], "causes": [], "actions": [], "confidence": 0.0, "data_sources": []}
    started = time.perf_counter()
    selected_model, work_mode = _select_model(user_prompt)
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
