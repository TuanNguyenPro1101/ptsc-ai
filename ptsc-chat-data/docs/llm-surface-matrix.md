# LLM Surface Matrix (governance + claim ledger)

**Status:** internal · **Owner:** CTO · **Created:** 2026-06-28 · **Source:** code-grounded
(`backend/config.py`, `llm.py`, `insight.py`, `rag_synthesis.py`, `fusion.py`,
`agents/excel_schema_import.py`, `agents/investigation.py`, `dashboard_summary.py`).

## Why this exists

ORCA is **deterministic-first, LLM-assist**. This matrix is the single place that
answers, per surface: *when do we call an LLM, with what, what happens on failure, does
the user see status, and — critically — what may we claim to a design partner.* It
prevents two failure modes: (1) the LLM silently "owning" a number, and (2) trust debt
from over-claiming a feature that is off or beta.

### Cross-cutting invariants (true for every surface)
- **LLM never owns a number.** Computed values come from deterministic SQL / builders.
  The LLM only *writes prose, picks a chart, or proposes a mapping a human confirms.*
  Enforced by: digit-gate (insight/dashboard summary), `sql_authority` (fusion), unit/
  number-invariance guards.
- **Anything that mutates imported data/mapping requires user confirmation** (AI Excel
  mapping is propose → review → confirm; confidence-clamped; applied/fallback/not-needed
  states).
- **Document-derived claims carry citations / abstain** (RAG synthesis grounding;
  source provenance badge).
- **Risky surfaces stay OFF for pilot** (web search/fusion, query decomposition, LLM
  reranker, semantic SQL cache, auto-email briefings) — do not enable "just because it
  exists."
- Every call logs `kind` (`llm.py`) → cost/latency telemetry substrate exists.

## Matrix

Models (config defaults): main `MODEL=gpt-5.4-mini`, `SAVING_MODEL`/most assist paths
`gpt-5.4-nano`. **"Prod" column = actual prod flag** (may differ from `config.py` default).

| Surface | When called | Model · timeout | Sent to LLM | Failure fallback | Blocks flow? | User sees | Prod flag |
|---|---|---|---|---|---|---|---|
| **planner** | Hard question only (heuristic/deterministic plan tried first) | main · — | question + schema summary | deterministic/heuristic plan | No | stage stepper ("đang phân tích") | on |
| **sql** | When deterministic builder doesn't cover the question | main · `SQL_TIMEOUT=30s` | question + schema DDL | abstain / "không đủ dữ liệu" | No | stepper | on |
| **insight** | After rows computed | main · `STREAM_POSTPROCESS=30s` | computed rows + question | deterministic summary; **digit-gate** rejects a fabricated ≥5-digit number and substitutes the deterministic summary (v95, `_query_pipeline._insight_digit_gate_passes`) | No | "đang viết insight" | on |
| **charts** | Chart-type selection | main · (with insight) | column shapes + units | safe fallback chart→table (v85 render-boundary) | No | chart renders | on |
| **rag_synthesis** | RAG/doc question (`ENABLE_RAG`) | `RAG_SYNTHESIS_MODEL=nano` · `12s` | retrieved chunks + question | abstain w/ "không tìm thấy trong tài liệu" | No | "Tài liệu nội bộ liên quan" + ProvenanceBadge | **on** (prod `ENABLE_RAG=true`; default false) |
| **fusion (SQL+RAG)** | `ENABLE_SQL_RAG_FUSION`, tier-gated | nano · — | sql_answer + chunks | single-modality (SQL-or-RAG) | No | source badge ("Kết hợp dữ liệu + tài liệu"); **numbers from SQL via `sql_authority`** | on |
| **import_mapping (AI Excel)** | Non-standard file, tier growth/business | `AI_EXCEL_IMPORT_MODEL=mini` · `45s` | column headers + sample values | positional/deterministic mapping; user review | **No** (user confirms before import) | mapping wizard: applied/fallback/not-needed + confidence | **on, tier-gated** (default false) |
| **dashboard_summary** | Once per import (durable cache) | main · — | the 9 KPI cards (computed) | deterministic fallback summary | No | "✨ Tóm tắt bởi AI" | on; `dash-summary-v2`, digit-gate + **causal-claim guard** |
| **investigation** | User runs "Điều tra biến động" | main · — | period-variance rows + RAG evidence | "chưa đủ dữ liệu" / abstain | No | contributor rows + evidence (NOT "root cause AI") | on; **period-variance, no multi-hop** |
| **report_review (POC)** | Admin runs `POST /api/agents/report-review/run` (not in chat) | insight-kind · — | PMO report free-text columns pulled by fixed SQL; overdue mode includes `overdue_reason` / `execution_summary` / `task_force_comments` | rows without a parsed verdict marked "(không phân loại được)"; evidence is normalized-substring verified; empty result → honest "chỉ có 1 kỳ" note | No | structured table {category, verdict, evidence, evidence_verified, confidence} + breakdown of verified evidence only | **OFF** (`REPORT_REVIEW_ENABLED=false`, D6) — `pmo_task_tracking`, single-snapshot; NOT wired to chat UI |
| **pmo_content_summary** | PMO detail answer asking vì sao / ý kiến / kiến nghị / kết quả, ≤ 40 rows | insight · 8s | subtask_code, lead_department, asked text columns (≤ 500 chars each) | deterministic list | No | "✨ Tóm tắt bởi AI (trích từ báo cáo)"; digit-gate + citation-gate | **ON** (`PMO_CONTENT_SUMMARY_ENABLED=true`) — owner signed off on D6 2026-09-12: PTSC report text may reach the external LLM |
| **definitions auto-suggest** | Admin glossary enrich | nano · — | column names/samples | skip | No | suggestion (admin approves) | on; admin-only, low-freq |
| **intent (web routing)** | Streaming intent classify | `LLM_INTENT_MODEL=nano` · `3s` | question | deterministic intent | No | — | on |
| **web_fusion / web_search** | — | nano / `gpt-5` · 6s/60s | — | n/a | — | — | **OFF** (`WEB_FUSION_ENABLED=false`, `WEB_SEARCH_AGENT_ENABLED=false`) |
| **LLM reranker** | — | nano · — | — | embedding rerank (on) | — | — | **OFF** (`RAG_LLM_RERANKER_ENABLED=false`; cross-encoder off) |
| **query decomposition** | — | — | — | single-shot SQL | — | — | **OFF** (`ENABLE_QUERY_DECOMPOSITION=false`) |
| **semantic SQL cache** | — | — | — | live SQL | — | — | **OFF** (`ENABLE_SEMANTIC_SQL_CACHE=false`) |
| **few-shot retrieval** | — | — | — | no exemplars | — | — | **OFF on prod** (`ENABLE_FEWSHOT_RETRIEVAL` default true, **prod false**) |
| **briefing summary** | Manual/preview only | main · — | dashboard digest | — | No | preview before send | **auto-send OFF** |

## Claim ledger — what we may say to a design partner

| Claim | Status | May say? |
|---|---|---|
| "Hỏi dữ liệu bằng tiếng Việt, số liệu tính từ SQL có kiểm chứng" | **Shipped** | ✅ Yes |
| "Dashboard cơ khí + tóm tắt AI, số liệu deterministic" | **Shipped** | ✅ Yes |
| "Đọc tài liệu nội bộ (PDF/DOCX/XLSX…) + trả lời có trích dẫn" | **Shipped** (prod RAG on) | ✅ Yes |
| "Import Excel không chuẩn, AI gợi ý mapping — bạn xác nhận" | **Shipped** (tier-gated) | ✅ Yes, **must say "bạn xác nhận"** |
| "Kết hợp số liệu + tài liệu (fusion)" | **Shipped** (tier-gated) | ✅ Yes |
| "Điều tra biến động có bằng chứng" | **Shipped** | ✅ Yes — **NOT** "root-cause AI" / "AI tìm nguyên nhân tự động" |
| "Tìm kiếm web / dữ liệu ngoài" | **OFF** | ❌ No — feature off for pilot |
| "Tự học từ câu hỏi (few-shot/semantic cache)" | **OFF on prod** | ❌ No |
| "Tự gửi briefing email hằng ngày" | **Auto-send OFF** | ⚠️ Only "preview/manual" |
| "Root-cause / multi-hop reasoning agent" | **Not built** | ❌ No — investigation is period-variance, single-hop |

## Maintenance
Update this file whenever a flag flips on prod, a surface's model/timeout changes, or a
new LLM surface is added. The claim ledger is the guard against trust debt — keep it
honest before any partner-facing demo or marketing copy.
