from urllib.parse import urlparse

import pandas as pd
from arq.connections import RedisSettings
from pydantic_settings import BaseSettings, SettingsConfigDict


class Settings(BaseSettings):
    model_config = SettingsConfigDict(env_file=".env", env_file_encoding="utf-8", extra="ignore")

    redis_url: str = "redis://localhost:6379/0"


def redis_settings_from_url(redis_url: str) -> RedisSettings:
    parsed = urlparse(redis_url)
    database = int(parsed.path.lstrip("/") or "0")
    return RedisSettings(
        host=parsed.hostname or "localhost",
        port=parsed.port or 6379,
        database=database,
        password=parsed.password,
    )


async def health_check(ctx: dict) -> str:
    return "ok"


async def profile_dataset(ctx: dict, path: str) -> dict:
    """ARQ-compatible dataset profiling task for Phase 3A queue integration."""
    dataframe = pd.read_csv(path) if path.lower().endswith(".csv") else pd.read_excel(path)
    return {
        "row_count": int(len(dataframe)),
        "column_count": int(len(dataframe.columns)),
        "column_names": [str(column) for column in dataframe.columns],
        "missing_values": {
            str(column): int(dataframe[column].isna().sum()) for column in dataframe.columns
        },
    }


class WorkerSettings:
    redis_settings = redis_settings_from_url(Settings().redis_url)
    functions = [health_check, profile_dataset]
