import os as _os
from pathlib import Path as _Path
from pydantic import model_validator
from pydantic_settings import BaseSettings, SettingsConfigDict

_ENV_FILE = _os.path.join(_os.path.dirname(_os.path.abspath(__file__)), "..", ".env")
_BASE_DIR = _Path(__file__).resolve().parent.parent  # ptsc-chat-data/
DEFAULT_WEB_FUSION_ALLOWED_DOMAINS = (
    "wikipedia.org,facebook.com,linkedin.com,moit.gov.vn,gso.gov.vn,"
    "vasi.org.vn,mta-vietnam.com,vneconomy.vn,baodautu.vn"
)


class Settings(BaseSettings):
    OPENAI_API_KEY: str = ""
    MODEL: str = "gpt-5.4-mini-2026-03-17"
    SAVING_MODEL: str = "gpt-5.4-nano-2026-03-17"
    LLM_LOG_FILE: str = "llm_interactions.jsonl"
    LLM_LOG_MAX_CHARS: int = 6000
    CACHE_DIR: str = ".cache"
    CACHE_TTL_SECONDS: int = 3600
    LOG_FILE: str = "query_log.jsonl"
    DB_PATH: str = "./ptsc_demo.db"
    DATA_CONNECTOR: str = "sqlite"
    DATABASE_URL: str = ""
    POSTGRES_POOL_MIN: int = 2
    POSTGRES_POOL_MAX: int = 20
    POSTGRES_POOL_TIMEOUT_SECONDS: float = 30.0
    # Connection liveness/recycling — Supabase closes idle server connections, so a
    # pooled conn can be dead when acquired ("SSL error: unexpected eof while reading").
    # check=ConnectionPool.check_connection validates on acquire; max_lifetime recycles
    # proactively (well under Supabase's idle timeout). 0 disables that knob.
    POSTGRES_POOL_CHECK_CONNECTION: bool = True
    POSTGRES_POOL_MAX_LIFETIME_SECONDS: float = 600.0
    POSTGRES_POOL_MAX_IDLE_SECONDS: float = 120.0
    # Enforce RLS on every public table at startup (Postgres only). Closes the
    # Supabase rls_disabled_in_public / sensitive_columns_exposed exposure. Owner
    # connection bypasses RLS so the backend is unaffected. Fail-open.
    ENFORCE_PUBLIC_RLS: bool = True
    # ADR-019: install the DDL event trigger that blocks creating a control-plane
    # table inside an org_<tenant> schema (kill-switch for the structural lock).
    ENABLE_CONTROL_PLANE_SHADOW_GUARD: bool = True
    AUDIT_RETENTION_DAYS: int = 90
    AUDIT_RETENTION_INTERVAL_SECONDS: int = 24 * 60 * 60
    BACKEND_PORT: int = 8010
    FRONTEND_PORT: int = 5173
    CORS_ORIGINS: str = "http://localhost:5173,http://localhost:3000"
    MAX_RESULT_ROWS: int = 100
    SQL_TIMEOUT_SECONDS: float = 30.0
    SQL_PIPELINE_TIMEOUT_SECONDS: float = 60.0
    STREAM_POSTPROCESS_TIMEOUT_SECONDS: float = 30.0
    CONVERSATION_STORE: str = "in_memory"
    REDIS_URL: str = ""
    TRACE_STORE: str = "in_memory"
    TRACE_LOG_FILE: str = "trace_log.jsonl"
    SESSION_TTL_SECONDS: int = 7200
    SQL_PROGRESS_HANDLER_STEPS: int = 10000
    PRODUCTION_MODE: bool = False
    ENABLE_PRODUCTION_UPGRADES: bool = False
    ENABLE_INSIGHT_FALLBACK_FORCE_MODE: bool = False
    ENABLE_FAST_DETERMINISTIC_POSTPROCESS: bool = True
    PMO_CONTENT_SUMMARY_ENABLED: bool = True
    # LLM-written trends/causes/actions over a deterministic PMO fact pack
    # (numbers stay the pipeline's; see pmo_analysis for the gates).
    PMO_ANALYSIS_ENABLED: bool = True
    REPORT_REVIEW_ENABLED: bool = False
    FAST_POSTPROCESS_MAX_ROWS: int = 25
    # W3b: stream insight summary word-by-word via insight_summary_delta SSE events
    # while full LLM insight resolves in background. Safe to disable if FE has issues.
    ENABLE_INSIGHT_STREAM: bool = True
    ENABLE_FLEXIBLE_MODEL_PRICING: bool = False
    ENABLE_ATOMIC_SEED_ENRICHMENT: bool = False
    # M1: per-user private memory layer (capture-only; no answer injection).
    USER_MEMORY_ENABLED: bool = True
    # M2: activate the M1 capture into personalization — reorder suggested
    # questions + seed a default narrative lens. HARD RULE: never touches a
    # number, SQL, or KPI selection. Ships flag-off; flip on after verify.
    USER_MEMORY_INJECT: bool = False
    DEMO_SCRIPT_MODE: bool = False
    RATE_LIMIT_ENABLED: bool = False
    RATE_LIMIT_WINDOW_SECONDS: int = 60
    RATE_LIMIT_MAX_REQUESTS: int = 30
    FEEDBACK_RATE_LIMIT_ENABLED: bool = True
    FEEDBACK_RATE_LIMIT_WINDOW_SECONDS: int = 600
    FEEDBACK_RATE_LIMIT_MAX_REQUESTS: int = 30
    FEEDBACK_SHEET_WEBHOOK_URL: str = ""
    FEEDBACK_SHEET_WEBHOOK_SECRET: str = ""
    FEEDBACK_SHEET_TIMEOUT_SECONDS: float = 8.0
    PUBLIC_DEMO_MODE: bool = False
    PUBLIC_DEMO_MAX_REQUESTS_PER_IP: int = 15
    PUBLIC_DEMO_BLOCK_ADMIN_ENDPOINTS: bool = True
    AUTH_ENABLED: bool = False
    AUTH_MODE: str = "header"
    APP_API_KEY: str = ""
    APP_API_KEY_HEADER: str = "X-App-Key"
    DEFAULT_USER_ID: str = "anonymous"
    DEFAULT_USER_ROLE: str = "Finance Viewer"
    AUTH_USER_HEADER: str = "X-App-User"
    AUTH_ROLE_HEADER: str = "X-App-Role"
    AUTH_DEPARTMENT_HEADER: str = "X-App-Department"
    AUTH_ORG_HEADER: str = "X-App-Org-Id"
    AUTH_JWT_SECRET: str = ""
    AUTH_JWT_ISSUER: str = ""
    AUTH_JWT_AUDIENCE: str = "authenticated"
    RBAC_ENABLED: bool = False
    OPERATIONS_STORE: str = "sqlite"
    OPERATIONS_DATABASE_URL: str = ""
    ENABLE_DECISION_LAYER: bool = True
    DECISION_AUTO_CONFIDENCE: float = 0.8
    DECISION_CLARIFY_CONFIDENCE: float = 0.5
    ENABLE_FEWSHOT_RETRIEVAL: bool = True
    FEWSHOT_TOP_K: int = 3
    # Phase 2 — VAS overlay (dim_account + dim_date + per-template journal views).
    # Toggle if a tenant prefers to disable VAS-aligned reporting for any reason.
    ENABLE_VAS_OVERLAY: bool = True
    ENABLE_SEMANTIC_SQL_CACHE: bool = False
    SEMANTIC_CACHE_SIMILARITY_THRESHOLD: float = 0.86
    LEARNING_STORE: str = "sqlite"
    LEARNING_DATABASE_URL: str = ""
    ENABLE_RAG: bool = False
    RAG_DATABASE_URL: str = ""
    RAG_TOP_K: int = 12
    RAG_SIMILARITY_THRESHOLD: float = 0.15
    RAG_CONFIDENCE_GATE: float = 0.0
    RAG_SYNTHESIS_ENABLED: bool = True
    RAG_SYNTHESIS_MODEL: str = "gpt-5.4-nano-2026-03-17"
    RAG_SYNTHESIS_MAX_TOKENS: int = 1200
    RAG_SYNTHESIS_CHUNK_CHAR_LIMIT: int = 1200
    RAG_SYNTHESIS_SOURCE_LIMIT: int = 5
    RAG_SYNTHESIS_TIMEOUT_SECONDS: float = 12.0
    # Embedding backend for RAG. One of:
    #   - "local-hash-v1"           : 256-dim deterministic hash; offline, weak Vietnamese recall.
    #   - "text-embedding-3-small"  : 1536-dim OpenAI; strong recall, sends text to OpenAI.
    #   - "multilingual-e5-base"    : 768-dim local sentence-transformers; offline fallback.
    RAG_EMBEDDING_MODEL: str = "text-embedding-3-small"
    RAG_EMBEDDING_BATCH_SIZE: int = 64
    RAG_RERANKER_ENABLED: bool = True
    RAG_RERANKER_MODEL: str = "gpt-5.4-nano-2026-03-17"
    RAG_RERANKER_TOP_N: int = 3
    RAG_CROSS_ENCODER_RERANKER_ENABLED: bool = False
    RAG_CROSS_ENCODER_MODEL: str = "cross-encoder/ms-marco-MiniLM-L-6-v2"
    RAG_DISPLAY_SCORE_GATE: float = 0.25
    RAG_SYNTHESIS_CACHE_TTL_SECONDS: int = 3600
    RAG_MAX_DISPLAY_SOURCES: int = 3
    RAG_LLM_RERANKER_ENABLED: bool = False
    # Premium SQL+RAG fusion. Single-modality SQL/RAG remains available to
    # lower tiers; only the fused answer path is gated by tier.
    ENABLE_SQL_RAG_FUSION: bool = True
    SQL_RAG_FUSION_TIERS: str = "growth,business"
    # LLM-based intent classifier for ambiguous RAG routing only.
    ENABLE_LLM_INTENT_CLASSIFIER: bool = True
    LLM_INTENT_MODEL: str = "gpt-5.4-nano-2026-03-17"
    LLM_INTENT_CONFIDENCE_THRESHOLD: float = 0.80
    LLM_INTENT_TIMEOUT_SECONDS: float = 3.0
    WEB_FUSION_ENABLED: bool = False
    WEB_FUSION_ALLOWED_DOMAINS: str = ""
    WEB_FUSION_MAX_RESULTS: int = 6
    WEB_FUSION_TIMEOUT_SECONDS: float = 6.0
    WEB_FUSION_MODEL: str = "gpt-5.4-nano-2026-03-17"
    WEB_SEARCH_AGENT_ENABLED: bool = False
    WEB_SEARCH_AGENT_DEFAULT_ON: bool = False
    WEB_SEARCH_AGENT_TIERS: str = "growth,business"
    WEB_SEARCH_MODEL: str = "gpt-5"
    WEB_SEARCH_TIMEOUT_SECONDS: float = 60.0
    WEB_SEARCH_MAX_SOURCES: int = 6
    WEB_SEARCH_CONTEXT_SIZE: str = "medium"
    AI_EXCEL_IMPORT_ENABLED: bool = False
    AI_EXCEL_IMPORT_TIERS: str = "growth,business"
    AI_EXCEL_IMPORT_MODEL: str = "gpt-5.4-mini-2026-03-17"
    AI_EXCEL_IMPORT_TIMEOUT_SECONDS: float = 45.0
    AI_EXCEL_IMPORT_MAX_FILES: int = 10
    AI_EXCEL_IMPORT_MAX_ROWS_PER_SHEET_SAMPLE: int = 50
    # MarkItDown local document normalization (RAG ingestion + AI Excel import sidecar).
    # Disabled by default; set MARKITDOWN_ENABLED=true to activate.
    MARKITDOWN_ENABLED: bool = False
    MARKITDOWN_MAX_FILE_MB: int = 20
    MARKITDOWN_MAX_OUTPUT_CHARS: int = 200000
    MARKITDOWN_ALLOWED_EXTENSIONS: str = "pdf,docx,pptx,xlsx,csv,json,xml,html,txt,zip"
    MARKITDOWN_ZIP_MAX_ENTRIES: int = 50
    # Firecrawl (self-host) — scrape a URL to markdown and ingest it as a standalone
    # RAG document (counts against the org's per-tier RAG doc limit, like a file upload).
    # Off by default; runs as a separate service (see docs/runbook/firecrawl-selfhost.md).
    FIRECRAWL_ENABLED: bool = False
    FIRECRAWL_BASE_URL: str = "http://localhost:3002"
    FIRECRAWL_API_KEY: str = ""  # blank for a self-host with USE_DB_AUTHENTICATION=false
    FIRECRAWL_TIMEOUT_SECONDS: float = 30.0
    BILLING_TRIAL_DAYS: int = 14
    APP_BASE_URL: str = "http://localhost:5173"
    BILLING_SUCCESS_URL: str = ""
    BILLING_CANCEL_URL: str = ""
    BILLING_PORTAL_RETURN_URL: str = ""
    STRIPE_PUBLISHABLE_KEY: str = ""
    STRIPE_SECRET_KEY: str = ""
    STRIPE_WEBHOOK_SECRET: str = ""
    STRIPE_PRICE_STARTER_USD_MONTHLY: str = ""
    STRIPE_PRICE_STARTER_USD_YEARLY: str = ""
    STRIPE_PRICE_GROWTH_USD_MONTHLY: str = ""
    STRIPE_PRICE_GROWTH_USD_YEARLY: str = ""
    STRIPE_PRICE_BUSINESS_USD_MONTHLY: str = ""
    STRIPE_PRICE_BUSINESS_USD_YEARLY: str = ""
    SUPABASE_URL: str = ""
    SUPABASE_ANON_KEY: str = ""
    SUPABASE_SERVICE_ROLE_KEY: str = ""
    SUPABASE_JWT_SECRET: str = ""
    # Email lifecycle (F-GTM.1) + support contact (PM decision D2 — 2026-05-18)
    RESEND_API_KEY: str = ""
    EMAIL_FROM: str = "noreply@orca.thegeng.com"
    SUPPORT_EMAIL: str = "brian.nguyen@thegeng.com"
    SUPPORT_PHONE: str = "+84 347 670 303"
    SUPPORT_ADDRESS: str = "ORCA AI · Hồ Chí Minh, Việt Nam"
    EMAIL_BRIEFINGS_ENABLED: bool = False
    INTERNAL_CRON_SECRET: str = ""
    # Comma-separated emails with cross-tenant superadmin access (cohort monitor, key management).
    SUPERADMIN_EMAILS: str = ""
    UNSUBSCRIBE_TOKEN_SECRET: str = ""
    INNGEST_SIGNING_KEY: str = ""
    # MCP gateway (F-MCP.1)
    MCP_GATEWAY_ENABLED: bool = False
    SENTRY_DSN: str = ""
    SENTRY_ENVIRONMENT: str = "production"
    SENTRY_TRACES_SAMPLE_RATE: float = 0.1
    TENANT_OVERRIDE_DIR: str = "./tenant_overrides"
    TENANT_DATASET_DIR: str = "./tenant_datasets"
    INTENT_MODEL: str = "gpt-5.4-nano-2026-03-17"
    SQL_MODEL: str = "gpt-5.4-mini-2026-03-17"
    REASONING_MODEL: str = "gpt-5.4-mini-2026-03-17"
    IMPORT_AI_SUMMARY_ENABLED: bool = False
    AMBIGUITY_CLARIFY_CONFIDENCE_THRESHOLD: float = 0.92
    AMBIGUITY_CONFIDENCE_GAP_THRESHOLD: float = 0.18
    # v8-SQL-hardening: Query Decomposition (disabled for pilot — variance + latency)
    ENABLE_QUERY_DECOMPOSITION: bool = False
    DECOMPOSITION_CONFIDENCE_THRESHOLD: float = 0.7
    DECOMPOSITION_MAX_HOPS: int = 5
    DECOMPOSITION_TIMEOUT_SECONDS: float = 30.0
    DECOMPOSITION_LLM_TIMEOUT_SECONDS: float = 5.0
    # v8-SQL-hardening: AST validation mode (shadow = log only, enforce = reject)
    SQL_AST_MODE: str = "shadow"
    # T2 (Phase 2): self-verify loop — after execute, run cheap sanity checks on
    # the result (empty result on should-have-data intent, NULL/zero headline, KPI
    # out of plausible range). On anomaly → re-ask the LLM once with the anomaly
    # hint; if still anomalous → mark low-confidence / abstain.
    # Cap at 1 retry. Fail-open: any error in verify → use original answer.
    SELF_VERIFY_ENABLED: bool = False
    # C2 (Phase 2): pipeline-backed chart drill-down.
    # When True, clicking a chart bar/segment triggers a new guarded pipeline query
    # (same allowlist, AST guard, LIMIT clamp) at a finer grain, with lineage recorded
    # in artifact_store. Ships flag-off; flip after shadow-diff verify.
    CHART_DRILL_ENABLED: bool = False

    @property
    def cors_origins_list(self) -> list[str]:
        return [origin.strip() for origin in self.CORS_ORIGINS.split(",") if origin.strip()]

    @property
    def production_upgrades_enabled(self) -> bool:
        return bool(self.PRODUCTION_MODE or self.ENABLE_PRODUCTION_UPGRADES)

    @property
    def web_fusion_allowed_domains_list(self) -> list[str]:
        raw = str(self.WEB_FUSION_ALLOWED_DOMAINS or "").strip() or DEFAULT_WEB_FUSION_ALLOWED_DOMAINS
        return [
            domain.strip().lower()
            for domain in raw.split(",")
            if domain.strip()
        ]

    @property
    def web_search_agent_tiers_list(self) -> list[str]:
        return [
            tier.strip().lower()
            for tier in str(self.WEB_SEARCH_AGENT_TIERS or "").split(",")
            if tier.strip()
        ] or ["growth", "business"]

    @property
    def ai_excel_import_tiers_list(self) -> list[str]:
        return [
            tier.strip().lower()
            for tier in str(self.AI_EXCEL_IMPORT_TIERS or "").split(",")
            if tier.strip()
        ] or ["growth", "business"]

    @property
    def sql_rag_fusion_tiers_list(self) -> list[str]:
        return [
            tier.strip().lower()
            for tier in str(self.SQL_RAG_FUSION_TIERS or "").split(",")
            if tier.strip()
        ] or ["growth", "business"]

    def validate_required_settings(self) -> None:
        if not self.OPENAI_API_KEY:
            raise ValueError("OPENAI_API_KEY is required. Set it in .env before starting the backend.")
        if self.OPENAI_API_KEY == "YOUR_OPENAI_API_KEY":
            raise ValueError("OPENAI_API_KEY is still set to placeholder. Update .env with a real key.")
        if not self.OPENAI_API_KEY.startswith("sk-"):
            raise ValueError("OPENAI_API_KEY format appears invalid. It should start with 'sk-'.")

    def validate_runtime_settings(self) -> None:
        conversation_store = str(self.CONVERSATION_STORE or "").strip().lower()
        if conversation_store not in {"in_memory", "redis"}:
            raise ValueError("CONVERSATION_STORE must be one of: in_memory, redis")

        trace_store = str(self.TRACE_STORE or "").strip().lower()
        if trace_store not in {"in_memory", "jsonl"}:
            raise ValueError("TRACE_STORE must be one of: in_memory, jsonl")

        data_connector = str(self.DATA_CONNECTOR or "").strip().lower()
        if data_connector not in {"sqlite", "duckdb", "postgres"}:
            raise ValueError("DATA_CONNECTOR must be one of: sqlite, duckdb, postgres")

        if data_connector == "postgres" and not str(self.DATABASE_URL or "").strip():
            raise ValueError("DATA_CONNECTOR=postgres requires DATABASE_URL to be set")

        if conversation_store == "redis" and not str(self.REDIS_URL or "").strip():
            raise ValueError("CONVERSATION_STORE=redis requires REDIS_URL to be set")

        if self.SESSION_TTL_SECONDS <= 0:
            raise ValueError("SESSION_TTL_SECONDS must be greater than 0")

        if self.SQL_PROGRESS_HANDLER_STEPS <= 0:
            raise ValueError("SQL_PROGRESS_HANDLER_STEPS must be greater than 0")

        if self.SQL_PIPELINE_TIMEOUT_SECONDS <= 0:
            raise ValueError("SQL_PIPELINE_TIMEOUT_SECONDS must be greater than 0")

        if self.STREAM_POSTPROCESS_TIMEOUT_SECONDS <= 0:
            raise ValueError("STREAM_POSTPROCESS_TIMEOUT_SECONDS must be greater than 0")

        if self.RATE_LIMIT_WINDOW_SECONDS <= 0:
            raise ValueError("RATE_LIMIT_WINDOW_SECONDS must be greater than 0")

        if self.RATE_LIMIT_MAX_REQUESTS <= 0:
            raise ValueError("RATE_LIMIT_MAX_REQUESTS must be greater than 0")

        if self.FEEDBACK_RATE_LIMIT_WINDOW_SECONDS <= 0:
            raise ValueError("FEEDBACK_RATE_LIMIT_WINDOW_SECONDS must be greater than 0")

        if self.FEEDBACK_RATE_LIMIT_MAX_REQUESTS <= 0:
            raise ValueError("FEEDBACK_RATE_LIMIT_MAX_REQUESTS must be greater than 0")

        if self.PUBLIC_DEMO_MAX_REQUESTS_PER_IP <= 0:
            raise ValueError("PUBLIC_DEMO_MAX_REQUESTS_PER_IP must be greater than 0")

        if self.AUTH_ENABLED and not str(self.AUTH_USER_HEADER or "").strip():
            raise ValueError("AUTH_ENABLED requires AUTH_USER_HEADER to be set")

        auth_mode = str(self.AUTH_MODE or "").strip().lower()
        if auth_mode not in {"header", "jwt", "hybrid"}:
            raise ValueError("AUTH_MODE must be one of: header, jwt, hybrid")

        if auth_mode in {"jwt", "hybrid"} and str(self.AUTH_JWT_ISSUER or "").strip() and not str(self.AUTH_JWT_SECRET or "").strip():
            raise ValueError("AUTH_MODE jwt/hybrid with AUTH_JWT_ISSUER requires AUTH_JWT_SECRET")

        if self.AUTH_ENABLED and self.PRODUCTION_MODE and not str(self.APP_API_KEY or "").strip():
            raise ValueError("PRODUCTION_MODE with AUTH_ENABLED requires APP_API_KEY")

        operations_store = str(self.OPERATIONS_STORE or "").strip().lower()
        if operations_store not in {"sqlite", "postgres"}:
            raise ValueError("OPERATIONS_STORE must be one of: sqlite, postgres")

        if operations_store == "postgres":
            operations_database_url = str(
                self.OPERATIONS_DATABASE_URL or self.LEARNING_DATABASE_URL or self.DATABASE_URL or ""
            ).strip()
            if not operations_database_url:
                raise ValueError("OPERATIONS_STORE=postgres requires OPERATIONS_DATABASE_URL, LEARNING_DATABASE_URL, or DATABASE_URL")

        if not (0 <= self.DECISION_CLARIFY_CONFIDENCE <= self.DECISION_AUTO_CONFIDENCE <= 1):
            raise ValueError("Decision confidence thresholds must satisfy 0 <= clarify <= auto <= 1")

        if self.FEWSHOT_TOP_K < 0:
            raise ValueError("FEWSHOT_TOP_K must be >= 0")

        learning_store = str(self.LEARNING_STORE or "").strip().lower()
        if learning_store not in {"sqlite", "postgres"}:
            raise ValueError("LEARNING_STORE must be one of: sqlite, postgres")

        if learning_store == "postgres" and not str(self.LEARNING_DATABASE_URL or "").strip():
            raise ValueError("LEARNING_STORE=postgres requires LEARNING_DATABASE_URL to be set")

        if self.ENABLE_RAG:
            rag_database_url = str(self.RAG_DATABASE_URL or self.LEARNING_DATABASE_URL or self.DATABASE_URL or "").strip()
            if not rag_database_url:
                raise ValueError("ENABLE_RAG=true requires RAG_DATABASE_URL, LEARNING_DATABASE_URL, or DATABASE_URL")

        if self.RAG_TOP_K <= 0:
            raise ValueError("RAG_TOP_K must be greater than 0")
        if not 0 <= self.RAG_SIMILARITY_THRESHOLD <= 1:
            raise ValueError("RAG_SIMILARITY_THRESHOLD must be between 0 and 1")
        if not 0 <= self.RAG_CONFIDENCE_GATE <= 1:
            raise ValueError("RAG_CONFIDENCE_GATE must be between 0 and 1")
        if self.RAG_SYNTHESIS_MAX_TOKENS <= 0:
            raise ValueError("RAG_SYNTHESIS_MAX_TOKENS must be greater than 0")
        if self.RAG_SYNTHESIS_CHUNK_CHAR_LIMIT <= 0:
            raise ValueError("RAG_SYNTHESIS_CHUNK_CHAR_LIMIT must be greater than 0")
        if self.RAG_SYNTHESIS_SOURCE_LIMIT <= 0:
            raise ValueError("RAG_SYNTHESIS_SOURCE_LIMIT must be greater than 0")
        if self.RAG_SYNTHESIS_TIMEOUT_SECONDS <= 0:
            raise ValueError("RAG_SYNTHESIS_TIMEOUT_SECONDS must be greater than 0")
        if not 0 <= self.LLM_INTENT_CONFIDENCE_THRESHOLD <= 1:
            raise ValueError("LLM_INTENT_CONFIDENCE_THRESHOLD must be between 0 and 1")
        if self.LLM_INTENT_TIMEOUT_SECONDS <= 0:
            raise ValueError("LLM_INTENT_TIMEOUT_SECONDS must be greater than 0")

        if self.WEB_FUSION_MAX_RESULTS <= 0:
            raise ValueError("WEB_FUSION_MAX_RESULTS must be greater than 0")

        if self.WEB_FUSION_TIMEOUT_SECONDS <= 0:
            raise ValueError("WEB_FUSION_TIMEOUT_SECONDS must be greater than 0")

        if self.WEB_SEARCH_TIMEOUT_SECONDS <= 0:
            raise ValueError("WEB_SEARCH_TIMEOUT_SECONDS must be greater than 0")

        if self.WEB_SEARCH_MAX_SOURCES <= 0:
            raise ValueError("WEB_SEARCH_MAX_SOURCES must be greater than 0")

        if self.AI_EXCEL_IMPORT_TIMEOUT_SECONDS <= 0:
            raise ValueError("AI_EXCEL_IMPORT_TIMEOUT_SECONDS must be greater than 0")

        if self.AI_EXCEL_IMPORT_MAX_FILES <= 0:
            raise ValueError("AI_EXCEL_IMPORT_MAX_FILES must be greater than 0")

        if self.AI_EXCEL_IMPORT_MAX_ROWS_PER_SHEET_SAMPLE <= 0:
            raise ValueError("AI_EXCEL_IMPORT_MAX_ROWS_PER_SHEET_SAMPLE must be greater than 0")

        if str(self.WEB_SEARCH_CONTEXT_SIZE or "").strip().lower() not in {"low", "medium", "high"}:
            raise ValueError("WEB_SEARCH_CONTEXT_SIZE must be one of: low, medium, high")

        if self.BILLING_TRIAL_DAYS <= 0:
            raise ValueError("BILLING_TRIAL_DAYS must be greater than 0")

        if self.PRODUCTION_MODE:
            for flag, name in (
                (self.AUTH_ENABLED, "AUTH_ENABLED"),
                (self.RBAC_ENABLED, "RBAC_ENABLED"),
                (self.RATE_LIMIT_ENABLED, "RATE_LIMIT_ENABLED"),
            ):
                if not flag:
                    raise ValueError(f"PRODUCTION_MODE requires {name}=true")

            localhost_origins = [
                origin
                for origin in self.cors_origins_list
                if "localhost" in origin.lower() or "127.0.0.1" in origin.lower()
            ]
            if localhost_origins:
                raise ValueError(
                    "PRODUCTION_MODE requires CORS_ORIGINS without localhost/127.0.0.1 entries"
                )

            if conversation_store != "redis":
                raise ValueError("PRODUCTION_MODE requires CONVERSATION_STORE=redis")

            if trace_store != "jsonl":
                raise ValueError("PRODUCTION_MODE requires TRACE_STORE=jsonl")

            auth_mode_val = str(self.AUTH_MODE or "").strip().lower()
            if auth_mode_val in {"header", "hybrid"}:
                raise ValueError(
                    "PRODUCTION_MODE requires AUTH_MODE=jwt; "
                    "header and hybrid modes allow header spoofing and are not permitted in production"
                )

            db_path = str(self.DB_PATH or "").strip().lower()
            if data_connector != "postgres" and db_path in {":memory:", "file::memory:"}:
                raise ValueError("PRODUCTION_MODE requires DB_PATH to be a persistent file path")

            if self.MCP_GATEWAY_ENABLED:
                raise ValueError(
                    "PRODUCTION_MODE requires MCP_GATEWAY_ENABLED=false until tenant-scoped MCP hardening is complete"
                )

    @model_validator(mode="after")
    def _resolve_relative_paths(self) -> "Settings":
        """Resolve cwd-relative paths to absolute, anchored at project root."""
        _path_fields = ("DB_PATH", "CACHE_DIR", "LOG_FILE", "LLM_LOG_FILE", "TRACE_LOG_FILE")
        for field in _path_fields:
            val = getattr(self, field, "")
            if val and not _Path(val).is_absolute() and not val.startswith("file:"):
                object.__setattr__(self, field, str(_BASE_DIR / val))
        return self

    model_config = SettingsConfigDict(env_file=_ENV_FILE, extra="ignore")

settings = Settings()
