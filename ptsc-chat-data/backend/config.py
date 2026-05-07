from pydantic_settings import BaseSettings, SettingsConfigDict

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
    BACKEND_PORT: int = 8010
    FRONTEND_PORT: int = 5173
    CORS_ORIGINS: str = "http://localhost:5173,http://localhost:3000"
    MAX_RESULT_ROWS: int = 100
    SQL_TIMEOUT_SECONDS: float = 30.0
    SQL_PIPELINE_TIMEOUT_SECONDS: float = 60.0
    STREAM_POSTPROCESS_TIMEOUT_SECONDS: float = 45.0
    CONVERSATION_STORE: str = "in_memory"
    REDIS_URL: str = ""
    TRACE_STORE: str = "in_memory"
    TRACE_LOG_FILE: str = "trace_log.jsonl"
    SESSION_TTL_SECONDS: int = 7200
    SQL_PROGRESS_HANDLER_STEPS: int = 10000
    PRODUCTION_MODE: bool = False
    ENABLE_PRODUCTION_UPGRADES: bool = False
    ENABLE_INSIGHT_FALLBACK_FORCE_MODE: bool = False
    ENABLE_FLEXIBLE_MODEL_PRICING: bool = False
    ENABLE_ATOMIC_SEED_ENRICHMENT: bool = False
    DEMO_SCRIPT_MODE: bool = False
    RATE_LIMIT_ENABLED: bool = False
    RATE_LIMIT_WINDOW_SECONDS: int = 60
    RATE_LIMIT_MAX_REQUESTS: int = 30
    AUTH_ENABLED: bool = False
    DEFAULT_USER_ID: str = "anonymous"
    DEFAULT_USER_ROLE: str = "Finance Viewer"
    AUTH_USER_HEADER: str = "X-PTSC-User"
    AUTH_ROLE_HEADER: str = "X-PTSC-Role"
    RBAC_ENABLED: bool = False
    ENABLE_DECISION_LAYER: bool = True
    DECISION_AUTO_CONFIDENCE: float = 0.8
    DECISION_CLARIFY_CONFIDENCE: float = 0.5
    ENABLE_FEWSHOT_RETRIEVAL: bool = False
    FEWSHOT_TOP_K: int = 3
    ENABLE_SEMANTIC_SQL_CACHE: bool = False
    SEMANTIC_CACHE_SIMILARITY_THRESHOLD: float = 0.86
    INTENT_MODEL: str = "gpt-5.4-nano-2026-03-17"
    SQL_MODEL: str = "gpt-5.4-mini-2026-03-17"
    REASONING_MODEL: str = "gpt-5.4-mini-2026-03-17"
    AMBIGUITY_CLARIFY_CONFIDENCE_THRESHOLD: float = 0.88
    AMBIGUITY_CONFIDENCE_GAP_THRESHOLD: float = 0.12

    @property
    def cors_origins_list(self) -> list[str]:
        return [origin.strip() for origin in self.CORS_ORIGINS.split(",") if origin.strip()]

    @property
    def production_upgrades_enabled(self) -> bool:
        return bool(self.PRODUCTION_MODE or self.ENABLE_PRODUCTION_UPGRADES)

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
        if data_connector not in {"sqlite", "duckdb"}:
            raise ValueError("DATA_CONNECTOR must be one of: sqlite, duckdb")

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

        if self.AUTH_ENABLED and not str(self.AUTH_USER_HEADER or "").strip():
            raise ValueError("AUTH_ENABLED requires AUTH_USER_HEADER to be set")

        if not (0 <= self.DECISION_CLARIFY_CONFIDENCE <= self.DECISION_AUTO_CONFIDENCE <= 1):
            raise ValueError("Decision confidence thresholds must satisfy 0 <= clarify <= auto <= 1")

        if self.FEWSHOT_TOP_K < 0:
            raise ValueError("FEWSHOT_TOP_K must be >= 0")

        if self.PRODUCTION_MODE:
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

            db_path = str(self.DB_PATH or "").strip().lower()
            if db_path in {":memory:", "file::memory:"}:
                raise ValueError("PRODUCTION_MODE requires DB_PATH to be a persistent file path")

    model_config = SettingsConfigDict(env_file=".env", extra="ignore")

settings = Settings()
