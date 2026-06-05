# Firecrawl self-host — URL → RAG ingestion (P1)

ORCA can ingest a **web URL as a standalone RAG document**: the URL is scraped to
markdown by a **self-hosted Firecrawl**, then ingested through the same pipeline as a
file upload — so it counts against the org's per-tier RAG doc limit identically.

ORCA only needs `FIRECRAWL_BASE_URL` (default `http://localhost:3002`). Firecrawl runs
as its **own** service — we do **not** vendor its code into this repo (AGPL-3.0 core;
keeping it a separate process avoids copyleft contamination).

## 1. Bring up Firecrawl (canonical path)

Firecrawl's own compose is the maintained, guaranteed-correct self-host. Published
images exist at `ghcr.io/firecrawl/{firecrawl,playwright-service,nuq-postgres}`.

```bash
git clone https://github.com/firecrawl/firecrawl.git
cd firecrawl
cp apps/api/.env.example .env        # self-host defaults: USE_DB_AUTHENTICATION=false
docker compose up -d                 # api on http://localhost:3002 (+ redis, playwright, rabbitmq, nuq-postgres)
```

Smoke-test the scrape endpoint ORCA uses:

```bash
curl -s -X POST http://localhost:3002/v1/scrape \
  -H 'Content-Type: application/json' \
  -d '{"url":"https://example.com","formats":["markdown"]}' | head -c 400
# expect: {"success":true,"data":{"markdown":"...","metadata":{"title":"Example Domain", ...}}}
```

## 2. Wire ORCA

Add to `ptsc-chat-data/.env`, then restart the backend:

```dotenv
FIRECRAWL_ENABLED=true
FIRECRAWL_BASE_URL=http://localhost:3002
# FIRECRAWL_API_KEY=        # leave blank when USE_DB_AUTHENTICATION=false
```

## 3. Use it

Workspace Hub → tab **Dữ liệu & RAG** → **Tài liệu RAG** card → paste a URL in
"Thêm từ URL" → it appears in the document list as a `webpage` doc and counts toward
the tier's RAG doc limit (admin only, same as file upload).

Failure modes (ORCA degrades gracefully):
- Firecrawl not running → HTTP 503, message "Không kết nối được Firecrawl…".
- Page blocked / empty extract → HTTP 400, "Firecrawl không trích xuất được nội dung…".
- Tier RAG doc limit reached → HTTP 402 (same as a file upload).

## 4. Scope / notes

- **P1 = single-URL scrape only.** No crawl/map/extract (Phase 2).
- **Prod:** deferred — bundle into the `sprint/partial-import-capability` → `v7` batch
  merge. See `docs/decisions/firecrawl-rag-ingestion.md`.
- Firecrawl is heavy (headless browser + queue). Do NOT fold it into the ORCA backend
  image; always run it as a separate service.
