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
    ncbi_email: str | None = None
    ncbi_tool: str | None = "dasman-diabetes-workstation"
    ncbi_api_key: str | None = None
    semantic_scholar_api_key: str | None = None

    storage_backend: str = "local"
    local_storage_root: str = "/app/storage"
    dataset_max_upload_bytes: int = 25 * 1024 * 1024
    image_max_upload_bytes: int = 15 * 1024 * 1024

    def validate_runtime_security(self) -> None:
        if self.app_env.lower() not in {"prod", "production"}:
            return

        if self.jwt_secret_key in WEAK_JWT_SECRETS or len(self.jwt_secret_key) < 32:
            raise RuntimeError("JWT_SECRET_KEY must be a strong secret in production")


@lru_cache
def get_settings() -> Settings:
    return Settings()
