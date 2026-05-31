"""Whitelist-only external company/web lookup for ORCA query responses."""

from __future__ import annotations

import json
import re
from html import unescape
from typing import Any
from urllib.parse import urlparse

import httpx

from artifact_store import create_artifact
from config import settings
from llm import generate_text_sync

_TAG_RE = re.compile(r"<[^>]+>")
_SPACE_RE = re.compile(r"\s+")
_TITLE_RE = re.compile(r"<title[^>]*>(.*?)</title>", re.IGNORECASE | re.DOTALL)
_META_DESC_RE = re.compile(
    r'<meta[^>]+name=["\']description["\'][^>]+content=["\'](.*?)["\']',
    re.IGNORECASE | re.DOTALL,
)
_URL_RE = re.compile(r"https?://[^\s)>\]]+")


def _normalize_domain(domain: str) -> str:
    value = str(domain or "").strip().lower()
    if value.startswith("http://") or value.startswith("https://"):
        parsed = urlparse(value)
        value = parsed.netloc or parsed.path
    return value.lstrip(".")


def _allowed_domains() -> list[str]:
    return [_normalize_domain(domain) for domain in settings.web_fusion_allowed_domains_list if _normalize_domain(domain)]


def _is_allowed_url(url: str, allowed_domains: list[str]) -> bool:
    parsed = urlparse(url)
    host = _normalize_domain(parsed.netloc)
    return any(host == domain or host.endswith(f".{domain}") for domain in allowed_domains)


def _strip_html(value: str) -> str:
    text = _TAG_RE.sub(" ", str(value or ""))
    return _SPACE_RE.sub(" ", unescape(text)).strip()


def _question_terms(question: str) -> set[str]:
    return {
        token
        for token in re.findall(r"[a-zA-Z0-9]{3,}", str(question or "").lower())
        if token not in {"the", "and", "for", "with", "this", "that", "what", "when", "where"}
    }


def _extract_urls(question: str) -> list[str]:
    return [match.group(0) for match in _URL_RE.finditer(str(question or ""))]


def _candidate_urls(question: str, allowed_domains: list[str]) -> list[str]:
    candidates: list[str] = []
    for url in _extract_urls(question):
        if _is_allowed_url(url, allowed_domains):
            candidates.append(url)
    for domain in allowed_domains:
        homepage = f"https://{domain}"
        if homepage not in candidates:
            candidates.append(homepage)
    return candidates[: max(int(settings.WEB_FUSION_MAX_RESULTS or 4), 1)]


def _fetch_page(url: str, *, timeout_seconds: float) -> dict[str, Any] | None:
    headers = {
        "User-Agent": "ORCA-WebFusion/1.0 (+https://orca.ai)",
        "Accept": "text/html,application/xhtml+xml",
    }
    with httpx.Client(follow_redirects=True, timeout=timeout_seconds) as client:
        response = client.get(url, headers=headers)
        response.raise_for_status()
        content_type = str(response.headers.get("content-type") or "").lower()
        if "text/html" not in content_type and "application/xhtml+xml" not in content_type:
            return None
        html = response.text
    title_match = _TITLE_RE.search(html)
    meta_match = _META_DESC_RE.search(html)
    title = _strip_html(title_match.group(1) if title_match else "")
    excerpt = _strip_html(meta_match.group(1) if meta_match else "")[:500]
    body = _strip_html(html)[:4000]
    parsed = urlparse(str(response.url))
    return {
        "title": title or parsed.netloc,
        "url": str(response.url),
        "domain": _normalize_domain(parsed.netloc),
        "excerpt": excerpt or body[:320],
        "body": body,
    }


def _score_hit(question: str, hit: dict[str, Any]) -> float:
    terms = _question_terms(question)
    if not terms:
        return 0.2
    haystack = " ".join(
        [
            str(hit.get("title") or "").lower(),
            str(hit.get("excerpt") or "").lower(),
            str(hit.get("domain") or "").lower(),
        ]
    )
    matches = sum(1 for term in terms if term in haystack)
    return round(min(1.0, 0.18 + matches / max(len(terms), 1)), 4)


def collect_external_sources(question: str) -> list[dict[str, Any]]:
    if not settings.WEB_FUSION_ENABLED:
        return []
    allowed_domains = _allowed_domains()
    if not allowed_domains:
        return []

    hits: list[dict[str, Any]] = []
    for url in _candidate_urls(question, allowed_domains):
        try:
            payload = _fetch_page(url, timeout_seconds=float(settings.WEB_FUSION_TIMEOUT_SECONDS or 6.0))
        except Exception:
            continue
        if not payload:
            continue
        payload["confidence"] = _score_hit(question, payload)
        hits.append(payload)

    hits.sort(key=lambda item: item.get("confidence", 0.0), reverse=True)
    trimmed = hits[: max(int(settings.WEB_FUSION_MAX_RESULTS or 4), 1)]
    return [
        {
            "title": str(item.get("title") or item.get("domain") or "External source"),
            "url": str(item.get("url") or ""),
            "domain": str(item.get("domain") or ""),
            "excerpt": str(item.get("excerpt") or ""),
            "confidence": float(item.get("confidence") or 0.0),
            "published_at": None,
            "source_type": "web",
            "body": str(item.get("body") or ""),
        }
        for item in trimmed
    ]


def synthesize_external_answer(question: str, sources: list[dict[str, Any]]) -> str:
    if not sources:
        return (
            "Tôi chưa tìm thấy nguồn ngoài workspace phù hợp trong whitelist hiện tại. "
            "Bạn có thể nêu rõ domain cần kiểm tra hoặc mở rộng danh sách domain được phép."
        )

    prompt_payload = {
        "question": question,
        "sources": [
            {
                "title": source.get("title"),
                "domain": source.get("domain"),
                "url": source.get("url"),
                "excerpt": source.get("excerpt"),
            }
            for source in sources
        ],
    }
    try:
        if not str(settings.OPENAI_API_KEY or "").strip().startswith("sk-"):
            raise RuntimeError("missing_openai_key")
        answer = generate_text_sync(
            kind="web_fusion",
            system_prompt=(
                "Bạn đang tổng hợp thông tin công ty từ nguồn ngoài workspace đã whitelist. "
                "Chỉ được dựa trên source list đã cho. Nếu nguồn mỏng hoặc mơ hồ, phải nói rõ giới hạn."
            ),
            user_prompt=(
                "Tóm tắt ngắn gọn bằng tiếng Việt và luôn nhắc rõ đây là nguồn ngoài workspace.\n\n"
                f"{json.dumps(prompt_payload, ensure_ascii=False)}"
            ),
            temperature=0.1,
            force_model=str(settings.WEB_FUSION_MODEL or settings.SAVING_MODEL),
            max_output_tokens=700,
        ).strip()
        if answer:
            return answer
    except Exception:
        pass

    best = sources[0]
    return (
        "Tôi đã kiểm tra nguồn ngoài workspace trong whitelist và đây là tín hiệu mạnh nhất hiện có: "
        f"{best.get('title') or best.get('domain')} — {best.get('excerpt') or 'không có mô tả ngắn.'}"
    )


def run_web_company_fusion(
    question: str,
    *,
    tenant_id: str | None = None,
    create_artifact_record: bool = False,
) -> dict[str, Any]:
    sources = collect_external_sources(question)
    answer = synthesize_external_answer(question, sources)
    payload = {
        "question": question,
        "answer": answer,
        "external_sources": [{key: value for key, value in source.items() if key != "body"} for source in sources],
        "response_type": "web_fusion",
    }

    if create_artifact_record:
        artifact = create_artifact(
            type="web_fusion",
            tenant_id=tenant_id,
            title=f"Web Fusion — {question[:80]}",
            summary=answer[:240],
            status="saved",
            content_json=payload,
            generated_by_capability="orca.web_company_fusion",
            model=str(settings.WEB_FUSION_MODEL or settings.SAVING_MODEL),
            prompt_version="web-fusion-v1",
            evidence=[
                {
                    "source_type": "web",
                    "source_ref": source.get("url", ""),
                    "citation": source.get("title") or source.get("domain") or source.get("url") or "",
                    "confidence": source.get("confidence"),
                }
                for source in payload["external_sources"]
            ],
            lineage={
                "query_id": "",
                "semantic_version": "",
                "dataset_version": "",
                "cache_key": "",
                "prompt_version": "web-fusion-v1",
            },
            created_by="agent:web_fusion",
        )
        payload["artifact_id"] = artifact.id

    return payload
