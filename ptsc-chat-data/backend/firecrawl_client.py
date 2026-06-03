"""Thin client for a self-hosted Firecrawl instance.

P1 scope: scrape ONE URL to markdown for RAG ingestion. No crawl/map/extract.
Firecrawl runs as a separate service (see ../docker-compose.firecrawl.yml and
docs/runbook/firecrawl-selfhost.md); ORCA only needs ``FIRECRAWL_BASE_URL``.
Auth is optional — a self-host with ``USE_DB_AUTHENTICATION=false`` needs no key.

Stdlib-only (urllib) on purpose: no new backend dependency.
"""
from __future__ import annotations

import json
import urllib.error
import urllib.request
from dataclasses import dataclass

from config import settings


class FirecrawlError(Exception):
    """Scrape failed for a content reason (bad URL, blocked, empty result)."""


class FirecrawlUnavailable(FirecrawlError):
    """Firecrawl service unreachable — most likely it is not running."""


@dataclass
class ScrapeResult:
    markdown: str
    title: str
    source_url: str


def _scrape_endpoint() -> str:
    base = str(settings.FIRECRAWL_BASE_URL or "").strip().rstrip("/")
    return f"{base}/v1/scrape"


def scrape_url(url: str, *, timeout: float | None = None) -> ScrapeResult:
    """Scrape ``url`` to markdown via Firecrawl. Raises FirecrawlUnavailable when
    the service can't be reached, FirecrawlError on a content/validation problem."""
    target = str(url or "").strip()
    if not target.lower().startswith(("http://", "https://")):
        raise FirecrawlError("URL phải bắt đầu bằng http:// hoặc https://")

    payload = json.dumps(
        {"url": target, "formats": ["markdown"], "onlyMainContent": True}
    ).encode("utf-8")
    request = urllib.request.Request(_scrape_endpoint(), data=payload, method="POST")
    request.add_header("Content-Type", "application/json")
    api_key = str(settings.FIRECRAWL_API_KEY or "").strip()
    if api_key:
        request.add_header("Authorization", f"Bearer {api_key}")

    resolved_timeout = timeout if timeout is not None else float(settings.FIRECRAWL_TIMEOUT_SECONDS or 30.0)
    try:
        with urllib.request.urlopen(request, timeout=resolved_timeout) as response:
            body = json.loads(response.read().decode("utf-8"))
    except urllib.error.HTTPError as exc:
        # Service is up but rejected the request (e.g. 4xx) — treat as content error.
        raise FirecrawlError(f"Firecrawl từ chối yêu cầu (HTTP {exc.code}).") from exc
    except (urllib.error.URLError, TimeoutError, OSError) as exc:
        raise FirecrawlUnavailable(
            "Không kết nối được Firecrawl. Hãy khởi động dịch vụ self-host "
            "(xem docs/runbook/firecrawl-selfhost.md)."
        ) from exc
    except json.JSONDecodeError as exc:
        raise FirecrawlError("Firecrawl trả về dữ liệu không hợp lệ.") from exc

    # Firecrawl v1: { success, data: { markdown, metadata: { title, sourceURL } } }.
    # Some builds return the fields at the top level — fall back to that.
    data = body.get("data") if isinstance(body, dict) else None
    if not isinstance(data, dict):
        data = body if isinstance(body, dict) else {}
    markdown = str(data.get("markdown") or "").strip()
    if not markdown:
        raise FirecrawlError("Firecrawl không trích xuất được nội dung từ URL này.")
    metadata = data.get("metadata") if isinstance(data.get("metadata"), dict) else {}
    title = str((metadata or {}).get("title") or "").strip() or target
    return ScrapeResult(markdown=markdown, title=title, source_url=target)
