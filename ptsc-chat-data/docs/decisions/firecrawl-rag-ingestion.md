# Firecrawl for RAG Ingestion — Assessment — 2026-06-03

## TL;DR

**Firecrawl enriches ORCA — but as a *RAG ingestion* path (URL → markdown → chunk → tenant RAG store), NOT as a replacement for the live web-search feature.** They are different layers and complementary.

**Decision (2026-06-03, owner): assessment locked, build deferred.** Do NOT build now. Firecrawl Phase 1 PoC will be picked up *after* current priorities (partial-import merge, pilot) and, when done, will be **bundled into the same batch that merges `sprint/partial-import-capability` → `v7-fast-track`** (one deploy, not piecemeal).

**Open decision still owed by owner before Phase 1 starts:** cloud API vs self-host (see §4). Default recommendation: **cloud API first**.

---

## 1. What Firecrawl is — and how it differs from our current web search

| | Web search today (`backend/agents/web_company_fusion.py`) | Firecrawl |
|---|---|---|
| Mechanism | OpenAI hosted `web_search` tool (`responses.create`) | Scraping / ingestion pipeline |
| Lifecycle | **Live, per-query, ephemeral** (not stored) | **Persistent** — content lands in the tenant RAG store |
| Answers | "What's the latest industry news?" | "Per regulation X on this gov site, …" |
| Output | An answer, now | **Clean markdown** → chunk → embed |

They do not compete. Web search = live context for one question. Firecrawl = turn external *sources* (URLs) into durable tenant knowledge.

## 2. Why it fits ORCA

- ORCA already has a tenant RAG document store (upload PDF/docx) and, on the subagents branch, **markitdown markdown-normalization for RAG ingestion**. Firecrawl emits **markdown** → drops straight into that existing pipeline. Minimal glue.
- Most real VN business sources are **URLs, not files**: company website, intranet, government regulations, supplier price lists, industry news, tender/bidding portals. Firecrawl converts those into RAG-ready text.
- Endpoints: **Scrape** (1 URL → markdown/JSON), **Map** (list a site's URLs), **Crawl** (whole site), **Extract** (schema → structured JSON), Search, Agent.

## 3. Tradeoffs / risks (must respect)

- **License: core is AGPL-3.0** (SDKs are MIT). ORCA is closed SaaS → AGPL copyleft is sensitive. **Safe posture: call Firecrawl as a *separate service* (cloud API, or a standalone Docker container) via its MIT SDK — never vendor/modify the core into the ORCA repo.** That avoids copyleft contamination.
- **Self-host is heavy**: headless browser (Playwright) + queue + Redis. The Railway build is already slow from markitdown deps — do NOT fold Firecrawl into the ORCA backend image; keep it a separate service.
- **Cost**: firecrawl.dev cloud bills per page-credit → estimate against expected volume before committing.
- **VN quality**: must test scrape quality on Vietnamese government/regulation pages (odd layouts, embedded PDFs) before trusting it.

## 4. Recommended staged path (when un-deferred)

- **Phase 1 (small PoC):** add a **"Thêm từ URL"** action beside "Upload file" in the document store → backend calls Firecrawl **scrape** (1 URL → markdown) → feed the existing RAG ingestion pipeline. Use **cloud API first** (dodges AGPL + infra) to validate value and VN scrape quality cheaply. Gate behind the same tier logic as RAG upload.
- **Phase 2 (only if Phase 1 proves value):** Map/Crawl whole sites (regulations, supplier catalogs); consider self-host (separate Docker service) to cut per-page cost; Extract schema → structured rows into data tables (beyond RAG).

**Do NOT:** vendor Firecrawl core into the repo; enable whole-site crawl on day one (cost + legal + scope).

## 5. Status

- [x] Assessment locked (this doc).
- [ ] Owner picks cloud vs self-host for Phase 1.
- [ ] Phase 1 PoC ("Thêm từ URL" → RAG) — deferred; bundle with the `sprint/partial-import-capability` → v7 batch merge.
