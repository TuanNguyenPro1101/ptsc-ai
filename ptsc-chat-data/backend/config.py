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
    BACKEND_PORT: int = 8000
    FRONTEND_PORT: int = 5173
    CORS_ORIGINS: str = "http://localhost:5173,http://localhost:3000"
    MAX_RESULT_ROWS: int = 100
    SQL_TIMEOUT_SECONDS: float = 30.0
    AMBIGUITY_CLARIFY_CONFIDENCE_THRESHOLD: float = 0.88
    AMBIGUITY_CONFIDENCE_GAP_THRESHOLD: float = 0.12

    @property
    def cors_origins_list(self) -> list[str]:
        return [origin.strip() for origin in self.CORS_ORIGINS.split(",") if origin.strip()]

    def validate_required_settings(self) -> None:
        if not self.OPENAI_API_KEY:
            raise ValueError("OPENAI_API_KEY is required. Set it in .env before starting the backend.")
        if self.OPENAI_API_KEY == "YOUR_OPENAI_API_KEY":
            raise ValueError("OPENAI_API_KEY is still set to placeholder. Update .env with a real key.")
        if not self.OPENAI_API_KEY.startswith("sk-"):
            raise ValueError("OPENAI_API_KEY format appears invalid. It should start with 'sk-'.")

    model_config = SettingsConfigDict(env_file=".env", extra="ignore")

settings = Settings()
