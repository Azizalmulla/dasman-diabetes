from functools import lru_cache

from pydantic import Field
from pydantic_settings import BaseSettings, SettingsConfigDict


class Settings(BaseSettings):
    model_config = SettingsConfigDict(env_file=".env", env_file_encoding="utf-8", extra="ignore")

    app_env: str = "local"
    project_name: str = "Diabetes AI Scientist Workstation"

    database_url: str = Field(
        default="postgresql+asyncpg://dasman:dasman@localhost:5432/dasman_diabetes"
    )
    sync_database_url: str = Field(
        default="postgresql+psycopg://dasman:dasman@localhost:5432/dasman_diabetes"
    )
    redis_url: str = "redis://localhost:6379/0"

    jwt_secret_key: str = "change-me-in-production"
    jwt_access_token_expire_minutes: int = 30
    jwt_refresh_token_expire_days: int = 30

    llm_provider: str = "openai"
    openai_api_key: str | None = None
    openai_model_main: str = "gpt-5.5"
    openai_model_router: str = "gpt-5.5"
    openai_model_vision: str = "gpt-5.5"

    storage_backend: str = "local"
    local_storage_root: str = "/app/storage"


@lru_cache
def get_settings() -> Settings:
    return Settings()
