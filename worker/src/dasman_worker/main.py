from arq.connections import RedisSettings
import pandas as pd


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
    redis_settings = RedisSettings(host="redis", port=6379, database=0)
    functions = [health_check, profile_dataset]
