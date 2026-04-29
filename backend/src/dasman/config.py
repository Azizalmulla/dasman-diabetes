from functools import lru_cache

from pydantic import Field
from pydantic_settings import BaseSettings, SettingsConfigDict

WEAK_JWT_SECRETS = {
    "",
    "secret",
    "password",
    "change-me",
    "change-me-in-production",
}


class Settings(BaseSettings):
    model_config = SettingsConfigDict(env_file=".env", env_file_encoding="utf-8", extra="ignore")

    app_env: str = "local"
    project_name: str = "Diabetes AI Scientist Workstation"
    cors_origins: str = "http://localhost:3000"

    database_url: str = Field(
        default="postgresql+asyncpg://dasman:dasman@localhost:5432/dasman_diabetes"
    )
    sync_database_url: str = Field(
        default="postgresql+psycopg://dasman:dasman@localhost:5432/dasman_diabetes"
    )
    redis_url: str = "redis://localhost:6379/0"

    jwt_secret_key: str = "change-me-in-production"
    jwt_algorithm: str = "HS256"
    jwt_access_token_expire_minutes: int = 30
    jwt_refresh_token_expire_days: int = 30

    llm_provider: str = "openai"
    openai_api_key: str | None = None
    openai_model_main: str = "gpt-5.5"
    openai_model_router: str = "gpt-5.5"
    openai_model_critic: str = "gpt-5.5"
    openai_model_safety: str = "gpt-5.5"
    openai_model_vision: str = "gpt-5.5"
    openai_base_url: str = "https://api.openai.com/v1"
    prompt_registry_path: str = "/docs/prompts"

    enable_real_evidence_tools: bool = False
    pubmed_max_results: int = 5
    semantic_scholar_max_results: int = 5
    clinical_trials_max_results: int = 5
    external_evidence_total_source_cap: int = 12
    external_tool_timeout_seconds: float = 10.0
    max_agent_prompt_chars: int = 12_000
    max_llm_payload_chars: int = 60_000
    ncbi_email: str | None = None
    ncbi_tool: str | None = "dasman-diabetes-workstation"
    ncbi_api_key: str | None = None
    semantic_scholar_api_key: str | None = None

    storage_backend: str = "local"
    local_storage_root: str = "/app/storage"
    dataset_max_upload_bytes: int = 25 * 1024 * 1024
    image_max_upload_bytes: int = 15 * 1024 * 1024

    def validate_runtime_security(self) -> None:
        self._validate_required_runtime_config()
        if self.app_env.lower() not in {"prod", "production"}:
            return

        if self.jwt_secret_key in WEAK_JWT_SECRETS or len(self.jwt_secret_key) < 32:
            raise RuntimeError("JWT_SECRET_KEY must be a strong secret in production")
        if "*" in [origin.strip() for origin in self.cors_origins.split(",")]:
            raise RuntimeError("CORS_ORIGINS must not include '*' in production")

    def validate_llm_runtime(self) -> None:
        if not self.openai_api_key:
            raise RuntimeError("OPENAI_API_KEY is required before starting an AI workflow")
        if not self.openai_model_main:
            raise RuntimeError("OPENAI_MODEL_MAIN is required before starting an AI workflow")
        if not self.openai_model_router:
            raise RuntimeError("OPENAI_MODEL_ROUTER is required before starting an AI workflow")
        if not self.openai_model_critic:
            raise RuntimeError("OPENAI_MODEL_CRITIC is required before starting an AI workflow")
        if not self.openai_model_safety:
            raise RuntimeError("OPENAI_MODEL_SAFETY is required before starting an AI workflow")

    def validate_vision_runtime(self) -> None:
        if not self.openai_api_key:
            raise RuntimeError("OPENAI_API_KEY is required before starting an imaging workflow")
        if not self.openai_model_vision:
            raise RuntimeError(
                "OPENAI_MODEL_VISION is required before starting an imaging workflow"
            )

    def _validate_required_runtime_config(self) -> None:
        required_values = {
            "DATABASE_URL": self.database_url,
            "SYNC_DATABASE_URL": self.sync_database_url,
            "REDIS_URL": self.redis_url,
            "JWT_SECRET_KEY": self.jwt_secret_key,
            "LOCAL_STORAGE_ROOT": self.local_storage_root,
        }
        missing = [name for name, value in required_values.items() if not str(value or "").strip()]
        if missing:
            raise RuntimeError(f"Missing required runtime configuration: {', '.join(missing)}")
        if self.storage_backend != "local":
            raise RuntimeError(
                "Only STORAGE_BACKEND=local is supported in the current deployment profile"
            )
        if self.dataset_max_upload_bytes <= 0:
            raise RuntimeError("DATASET_MAX_UPLOAD_BYTES must be greater than zero")
        if self.image_max_upload_bytes <= 0:
            raise RuntimeError("IMAGE_MAX_UPLOAD_BYTES must be greater than zero")
        if self.external_evidence_total_source_cap < 0:
            raise RuntimeError("EXTERNAL_EVIDENCE_TOTAL_SOURCE_CAP must not be negative")
        if self.max_agent_prompt_chars <= 0:
            raise RuntimeError("MAX_AGENT_PROMPT_CHARS must be greater than zero")
        if self.max_llm_payload_chars <= 0:
            raise RuntimeError("MAX_LLM_PAYLOAD_CHARS must be greater than zero")


@lru_cache
def get_settings() -> Settings:
    return Settings()
