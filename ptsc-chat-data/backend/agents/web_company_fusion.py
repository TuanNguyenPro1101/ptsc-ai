"""Premium web search agent for ORCA workspace + open-web synthesis."""

from __future__ import annotations

import json
import re
from typing import Any
from urllib.parse import urlparse

from artifact_store import create_artifact
from config import settings
from llm import (
    _extract_response_text,
    _field,
    _log_llm_interaction,
    _normalize_usage,
    generate_text_sync,
    get_sync_client,
)
from pii import mask as _pii_mask

_SPACE_RE = re.compile(r"\s+")
_URL_RE = re.compile(r"https?://[^\s)>\]]+")
_DOMAIN_RE = re.compile(r"\b(?:[a-z0-9-]+\.)+[a-z]{2,}\b", flags=re.IGNORECASE)
_NUMBER_RE = re.compile(
    r"\b\d[\d.,]*(?:\s*(?:vnd|vnđ|đ|usd|eur|%|ty|tỷ|trieu|triệu|nghin|nghìn))?\b",
    flags=re.IGNORECASE,
)
# Long figures (>=5 digits, e.g. financial amounts) are stripped from the public web
# query as defense-in-depth — they are sensitive and useless for search. 4-digit years
# (e.g. 2026) are kept on purpose for temporal relevance.
_LONG_NUMBER_RE = re.compile(r"\d[\d.,]{3,}\d")

_SOURCE_ALIAS_TO_DOMAIN = {
    "moit": "moit.gov.vn",
    "gso": "gso.gov.vn",
    "vasi": "vasi.org.vn",
    "vneconomy": "vneconomy.vn",
    "bao dau tu": "baodautu.vn",
    "báo đầu tư": "baodautu.vn",
    "mta vietnam": "mta-vietnam.com",
    "mta-vietnam": "mta-vietnam.com",
    "linkedin": "linkedin.com",
    "facebook": "facebook.com",
    "wikipedia": "wikipedia.org",
}


def _normalize_domain(value: str) -> str:
    raw = str(value or "").strip().lower()
    if not raw:
        return ""
    if raw.startswith("http://") or raw.startswith("https://"):
        parsed = urlparse(raw)
        raw = parsed.netloc or parsed.path
    return raw.lstrip(".")


def _question_source_domains(question: str) -> list[str]:
    normalized_question = str(question or "").strip().lower()
    matches: list[str] = []

    for url in _URL_RE.findall(normalized_question):
        host = _normalize_domain(urlparse(url).netloc)
        if host:
            matches.append(host)

    for token in _DOMAIN_RE.findall(normalized_question):
        host = _normalize_domain(token)
        if host:
            matches.append(host)

    for alias, domain in _SOURCE_ALIAS_TO_DOMAIN.items():
        if alias in normalized_question:
            matches.append(domain)

    deduped: list[str] = []
    seen: set[str] = set()
    for item in matches:
        if item in seen:
            continue
        seen.add(item)
        deduped.append(item)
    return deduped[:12]


def _strip_text(value: str) -> str:
    return _SPACE_RE.sub(" ", str(value or "")).strip()


def _public_web_query(question: str, source_domains: list[str]) -> str:
    """Build a search query that avoids tenant rows/entities by design."""
    masked = _pii_mask(str(question or ""))
    masked = _URL_RE.sub(" ", masked)
    masked = _NUMBER_RE.sub(" ", masked)
    normalized = masked.lower()
    topics: list[str] = ["bối cảnh công khai"]

    if re.search(r"cơ\s*khí|co\s*khi|manufacturing|sản\s*xuất|san\s*xuat|chế\s*tạo|che\s*tao", normalized):
        topics.append("ngành cơ khí chế tạo và sản xuất Việt Nam")
    if re.search(r"thị\s*trường|thi\s*truong|market|ngành|nganh|benchmark", normalized):
        topics.append("bối cảnh thị trường")
    if re.search(r"rủi\s*ro|rui\s*ro|risk", normalized):
        topics.append("rủi ro ngành")
    if re.search(r"lợi\s*nhuận|loi\s*nhuan|biên\s*lợi\s*nhuận|bien\s*loi\s*nhuan|profit|margin", normalized):
        topics.append("biên lợi nhuận doanh nghiệp sản xuất")
    if re.search(r"nguyên\s*vật\s*liệu|nguyen\s*vat\s*lieu|steel|thép|thep|chi\s*phí|chi\s*phi|cost", normalized):
        topics.append("chi phí nguyên vật liệu")
    if re.search(r"moit|gso|vasi|vneconomy|báo\s*đầu\s*tư|bao\s*dau\s*tu|mta", normalized):
        topics.append("nguồn Việt Nam")

    if len(topics) == 1:
        topics.append("thị trường doanh nghiệp Việt Nam")
    if source_domains:
        topics.append("ưu tiên nguồn " + ", ".join(source_domains[:6]))
    return _strip_text("; ".join(dict.fromkeys(topics)))[:360]


def _safe_excerpt(text: str, start_index: int, end_index: int) -> str:
    normalized = _strip_text(text)
    if not normalized:
        return ""
    start = max(int(start_index or 0), 0)
    end = max(int(end_index or start), start)
    window_start = max(start - 140, 0)
    window_end = min(end + 140, len(normalized))
    return normalized[window_start:window_end].strip()[:280]


def _extract_url_citations(response: Any) -> list[dict[str, Any]]:
    hits: list[dict[str, Any]] = []
    for item in _field(response, "output", []) or []:
        if _field(item, "type", "") != "message":
            continue
        for chunk in _field(item, "content", []) or []:
            if _field(chunk, "type", "") != "output_text":
                continue
            text = str(_field(chunk, "text", "") or "")
            for annotation in _field(chunk, "annotations", []) or []:
                if _field(annotation, "type", "") != "url_citation":
                    continue
                url = str(_field(annotation, "url", "") or "").strip()
                if not url:
                    continue
                hits.append(
                    {
                        "title": str(_field(annotation, "title", "") or "").strip(),
                        "url": url,
                        "domain": _normalize_domain(urlparse(url).netloc),
                        "excerpt": _safe_excerpt(
                            text,
                            int(_field(annotation, "start_index", 0) or 0),
                            int(_field(annotation, "end_index", 0) or 0),
                        ),
                    }
                )
    return hits


def _extract_search_urls(response: Any) -> list[str]:
    urls: list[str] = []
    for item in _field(response, "output", []) or []:
        if _field(item, "type", "") != "web_search_call":
            continue
        action = _field(item, "action", {}) or {}
        for source in _field(action, "sources", []) or []:
            url = str(_field(source, "url", "") or "").strip()
            if url:
                urls.append(url)
    return urls


def _dedupe_external_sources(
    citations: list[dict[str, Any]],
    search_urls: list[str],
) -> list[dict[str, Any]]:
    merged: list[dict[str, Any]] = []
    seen: set[str] = set()

    for index, item in enumerate(citations):
        url = str(item.get("url") or "").strip()
        if not url or url in seen:
            continue
        seen.add(url)
        merged.append(
            {
                "title": str(item.get("title") or item.get("domain") or "Web source"),
                "url": url,
                "domain": str(item.get("domain") or _normalize_domain(urlparse(url).netloc)),
                "excerpt": str(item.get("excerpt") or ""),
                "confidence": round(max(0.45, 0.98 - index * 0.08), 4),
                "published_at": None,
                "source_type": "web",
            }
        )

    for index, url in enumerate(search_urls):
        normalized_url = str(url or "").strip()
        if not normalized_url or normalized_url in seen:
            continue
        seen.add(normalized_url)
        domain = _normalize_domain(urlparse(normalized_url).netloc)
        merged.append(
            {
                "title": domain or "Web source",
                "url": normalized_url,
                "domain": domain,
                "excerpt": "",
                "confidence": round(max(0.3, 0.5 - index * 0.03), 4),
                "published_at": None,
                "source_type": "web",
            }
        )

    return merged[: max(int(settings.WEB_SEARCH_MAX_SOURCES or 6), 1)]


def _summarize_sql_answer(sql_answer: dict[str, Any] | None) -> dict[str, Any]:
    payload = dict(sql_answer or {})
    rows = payload.get("rows") or []
    columns = payload.get("columns") or []
    if not rows:
        return {"available": False, "text": "Không có kết quả SQL nội bộ phù hợp.", "rows": [], "columns": []}
    lines = []
    for index, row in enumerate(rows[:6], start=1):
        if isinstance(row, dict):
            pairs = [f"{key}: {value}" for key, value in list(row.items())[:8]]
            lines.append(f"{index}. " + ", ".join(pairs))
        else:
            lines.append(f"{index}. {row}")
    return {
        "available": True,
        "text": "\n".join(lines),
        "rows": rows,
        "columns": columns,
        "sql": payload.get("sql") or "",
        "tables_used": payload.get("tables_used") or [],
    }


def _summarize_rag_answer(rag_answer: dict[str, Any] | None) -> dict[str, Any]:
    hits = list((rag_answer or {}).get("hits") or [])
    if not hits:
        return {"available": False, "text": "Không có tài liệu nội bộ liên quan.", "hits": []}
    lines = []
    for index, hit in enumerate(hits[:4], start=1):
        citation = hit.get("citation") or hit.get("title") or hit.get("doc_id") or f"Nguồn {index}"
        content = str(hit.get("content") or hit.get("snippet") or "").strip()[:420]
        lines.append(f"[{index}] {citation}: {content}")
    return {"available": True, "text": "\n".join(lines), "hits": hits}


def _internal_only_fusion_answer(
    *,
    sql_summary: dict[str, Any],
    rag_summary: dict[str, Any],
    web_notice: str,
) -> str:
    parts = [f"Nguồn web: {web_notice}"]
    if sql_summary.get("available"):
        parts.append("Dữ liệu nội bộ: đã tìm thấy bảng số liệu liên quan trong workspace; xem bảng kết quả để đối chiếu chi tiết.")
    else:
        parts.append("Dữ liệu nội bộ: chưa có bảng số liệu nội bộ đủ rõ cho câu hỏi này.")
    if rag_summary.get("available"):
        parts.append("Tài liệu nội bộ: workspace có tài liệu tham chiếu liên quan để bổ sung bối cảnh.")
    else:
        parts.append("Tài liệu nội bộ: chưa có tài liệu liên quan trong workspace.")
    parts.append("Nhận định: kết quả hiện tại chỉ dựa trên dữ liệu nội bộ. Bật Web Search để bổ sung bối cảnh thị trường và nguồn bên ngoài.")
    return "\n".join(parts)


def _fallback_answer_with_sources(
    *,
    external_sources: list[dict[str, Any]],
    sql_summary: dict[str, Any],
    rag_summary: dict[str, Any],
) -> str:
    best = external_sources[0] if external_sources else {}
    parts = []
    if sql_summary.get("available"):
        parts.append("Dữ liệu nội bộ: workspace có số liệu liên quan trong bảng kết quả.")
    else:
        parts.append("Dữ liệu nội bộ: chưa có bảng số liệu nội bộ đủ rõ cho câu hỏi này.")
    if external_sources:
        parts.append(
            "Bối cảnh web: "
            f"{best.get('title') or best.get('domain') or 'Nguồn web'}"
            + (
                f" — {best.get('excerpt')}"
                if str(best.get("excerpt") or "").strip()
                else ""
            )
        )
    else:
        parts.append("Bối cảnh web: chưa tìm thấy nguồn phù hợp để trích dẫn.")
    if rag_summary.get("available"):
        parts.append("Tài liệu nội bộ: workspace có tài liệu liên quan để đối chiếu thêm.")
    parts.append("Nhận định: xem riêng dữ liệu nội bộ và nguồn web trước khi ra quyết định, tránh trộn lẫn hai lớp thông tin.")
    return "\n".join(parts)


def _synthesize_with_internal_and_web(
    question: str,
    *,
    web_answer: str,
    external_sources: list[dict[str, Any]],
    sql_summary: dict[str, Any],
    rag_summary: dict[str, Any],
) -> str:
    if not str(settings.OPENAI_API_KEY or "").strip().startswith("sk-"):
        return ""

    prompt_payload = {
        "cau_hoi": _pii_mask(question),
        "du_lieu_noi_bo_he_thong": sql_summary["text"],
        "tai_lieu_noi_bo": rag_summary["text"],
        "thong_tin_tu_web": web_answer,
        "nguon_web": [
            {
                "tieu_de": source.get("title"),
                "trang": source.get("domain"),
                "trich_dan": source.get("excerpt"),
            }
            for source in external_sources
        ],
    }
    return generate_text_sync(
        kind="web_fusion_synthesis",
        system_prompt=(
            "Bạn là chuyên gia phân tích của ORCA, viết cho lãnh đạo doanh nghiệp Việt Nam. "
            "Tổng hợp thông tin từ web và dữ liệu nội bộ thành câu trả lời tiếng Việt tự nhiên, "
            "mạch lạc, ngắn gọn. Không bịa số liệu. Phân biệt rõ thông tin từ web với dữ liệu nội bộ. "
            "Tuyệt đối không dùng thuật ngữ kỹ thuật hay tên trường dữ liệu trong câu trả lời "
            "(không viết 'evidence', 'web_sources', 'web_summary', 'SQL', 'RAG'...)."
        ),
        user_prompt=(
            "Viết câu trả lời tiếng Việt cho câu hỏi, dựa trên thông tin bên dưới. "
            "Mở đầu bằng kết luận chính trong 1-2 câu, rồi nêu vài ý hỗ trợ ngắn gọn. "
            "Khi dùng thông tin từ web, nói tự nhiên là 'theo nguồn bên ngoài'; khi dùng số liệu nội bộ, nói 'theo dữ liệu nội bộ'. "
            "Nếu nguồn web không đề cập trực tiếp chủ đề được hỏi, nêu ngắn gọn một lần và gợi ý loại nguồn nên bổ sung — không lặp lại dài dòng.\n\n"
            f"{json.dumps(prompt_payload, ensure_ascii=False)}"
        ),
        temperature=0.1,
        force_model=str(settings.WEB_SEARCH_MODEL or settings.SAVING_MODEL),
        max_output_tokens=800,
        timeout=float(settings.WEB_SEARCH_TIMEOUT_SECONDS or 12.0),
    ).strip()


def _search_web_and_summarize(
    question: str,
    *,
    sql_summary: dict[str, Any],
    rag_summary: dict[str, Any],
) -> tuple[str, list[dict[str, Any]], str]:
    if not str(settings.OPENAI_API_KEY or "").strip().startswith("sk-"):
        raise RuntimeError("missing_openai_key")

    # Free web search: query with the user's actual question (PII-masked only) and do
    # NOT restrict to a domain whitelist — let the model find the most relevant pages.
    # (The old _public_web_query rewriter replaced the question with generic market
    # topics, so "tỷ giá hôm nay" searched "thị trường doanh nghiệp Việt Nam" instead.)
    masked = _LONG_NUMBER_RE.sub(" ", _pii_mask(str(question or "")))
    public_query = _SPACE_RE.sub(" ", masked).strip() or str(question or "").strip()
    tool_payload: dict[str, Any] = {
        "type": "web_search",
        "search_context_size": str(settings.WEB_SEARCH_CONTEXT_SIZE or "medium").strip().lower(),
    }

    system_prompt = (
        "Bạn là ORCA Premium Web Search Agent. "
        "Chỉ tìm và tóm tắt bối cảnh công khai trên web. "
        "Không suy đoán dữ liệu nội bộ của bất kỳ công ty nào."
    )
    user_prompt = (
        "Tìm trên web công khai để trả lời ĐÚNG câu hỏi dưới đây. Ưu tiên nguồn mới, uy tín, "
        "sát trọng tâm câu hỏi; nêu số liệu và ngày cụ thể nếu có. Không dùng hoặc yêu cầu dữ liệu nội bộ.\n\n"
        "Câu hỏi: " + public_query
    )

    response = get_sync_client().responses.create(
        model=str(settings.WEB_SEARCH_MODEL or "gpt-5"),
        input=[
            {"role": "system", "content": system_prompt},
            {"role": "user", "content": user_prompt},
        ],
        tools=[tool_payload],
        # Force the web_search tool so the model always searches (instead of sometimes
        # answering from memory with 0 sources). Only one tool is provided.
        tool_choice="required",
        include=["web_search_call.action.sources"],
        reasoning={"effort": "low"},
        # No `temperature`: gpt-5.x reasoning models reject temperature when
        # `reasoning` is set (400 "Unsupported parameter"). Reasoning models
        # ignore temperature anyway, so omitting it keeps this call working
        # across gpt-5 / gpt-5.4-mini / nano without branching on model name.
        max_output_tokens=900,
        timeout=float(settings.WEB_SEARCH_TIMEOUT_SECONDS or 12.0),
    )
    web_answer = _extract_response_text(response).strip()
    usage = _normalize_usage(_field(response, "usage"))
    model = str(_field(response, "model", settings.WEB_SEARCH_MODEL) or settings.WEB_SEARCH_MODEL)
    _log_llm_interaction(
        kind="web_search_agent",
        model=model,
        temperature=0.1,
        system_prompt=system_prompt,
        user_prompt=user_prompt,
        response_text=web_answer,
        usage=usage,
        work_mode="web_search",
    )
    citations = _extract_url_citations(response)
    search_urls = _extract_search_urls(response)
    # Cap to ~6 sources to keep the synthesis focused and costs predictable.
    external_sources = _dedupe_external_sources(citations, search_urls)[:6]
    try:
        answer = _synthesize_with_internal_and_web(
            question,
            web_answer=web_answer,
            external_sources=external_sources,
            sql_summary=sql_summary,
            rag_summary=rag_summary,
        )
    except Exception:
        answer = ""
    return answer or web_answer, external_sources, model


def run_web_company_fusion(
    question: str,
    *,
    tenant_id: str | None = None,
    sql_answer: dict[str, Any] | None = None,
    rag_answer: dict[str, Any] | None = None,
    web_search_enabled: bool = True,
    web_search_status: str = "enabled",
    web_search_notice: str | None = None,
    create_artifact_record: bool = False,
) -> dict[str, Any]:
    sql_summary = _summarize_sql_answer(sql_answer)
    rag_summary = _summarize_rag_answer(rag_answer)
    external_sources: list[dict[str, Any]] = []
    model_name = str(settings.WEB_SEARCH_MODEL or "gpt-5")
    answer = ""
    resolved_status = str(web_search_status or "enabled")
    resolved_notice = str(web_search_notice or "").strip() or None

    if not web_search_enabled:
        resolved_notice = resolved_notice or "Web Search đang tắt cho câu hỏi này."
        answer = _internal_only_fusion_answer(
            sql_summary=sql_summary,
            rag_summary=rag_summary,
            web_notice=resolved_notice,
        )
    else:
        try:
            answer, external_sources, model_name = _search_web_and_summarize(
                question,
                sql_summary=sql_summary,
                rag_summary=rag_summary,
            )
            if not answer:
                answer = _fallback_answer_with_sources(
                    external_sources=external_sources,
                    sql_summary=sql_summary,
                    rag_summary=rag_summary,
                )
        except Exception:
            resolved_status = "failed"
            resolved_notice = (
                resolved_notice
                or "Web Search tạm thời không khả dụng cho lượt hỏi này; kết quả đang dùng dữ liệu nội bộ."
            )
            answer = _internal_only_fusion_answer(
                sql_summary=sql_summary,
                rag_summary=rag_summary,
                web_notice=resolved_notice,
            )

    payload = {
        "question": question,
        "answer": answer,
        "external_sources": external_sources,
        "company_data": {
            "available": bool(sql_summary.get("available")),
            "rows": sql_summary.get("rows") or [],
            "columns": sql_summary.get("columns") or [],
            "sql": sql_summary.get("sql") or "",
            "tables_used": sql_summary.get("tables_used") or [],
        },
        "internal_documents": {
            "available": bool(rag_summary.get("available")),
            "hits": rag_summary.get("hits") or [],
        },
        "response_type": "web_fusion",
        "web_search_status": resolved_status,
        "web_search_notice": resolved_notice,
        "web_search_model": model_name,
    }

    if create_artifact_record:
        artifact = create_artifact(
            type="web_fusion",
            tenant_id=tenant_id,
            title=f"Web Fusion — {question[:80]}",
            summary=answer[:240],
            status="saved",
            content_json=payload,
            generated_by_capability="orca.web_search_agent",
            model=model_name,
            prompt_version="web-search-agent-v1",
            evidence=[
                {
                    "source_type": "web",
                    "source_ref": source.get("url", ""),
                    "citation": source.get("title") or source.get("domain") or source.get("url") or "",
                    "confidence": source.get("confidence"),
                }
                for source in external_sources
            ],
            lineage={
                "query_id": "",
                "semantic_version": "",
                "dataset_version": "",
                "cache_key": "",
                "prompt_version": "web-search-agent-v1",
            },
            created_by="agent:web_search_agent",
        )
        payload["artifact_id"] = artifact.id

    return payload
