from urllib.parse import urlparse

from arq import create_pool
from arq.connections import RedisSettings

from dasman.config import Settings


def redis_settings_from_url(redis_url: str) -> RedisSettings:
    parsed = urlparse(redis_url)
    database = int(parsed.path.lstrip("/") or "0")
    return RedisSettings(
        host=parsed.hostname or "localhost",
        port=parsed.port or 6379,
        database=database,
        password=parsed.password,
    )


async def enqueue_agent_run(agent_run_id: str, *, settings: Settings) -> str:
    redis = await create_pool(redis_settings_from_url(settings.redis_url))
    try:
        job = await redis.enqueue_job(
            "run_agent_workflow",
            agent_run_id,
            _job_id=f"agent-run:{agent_run_id}",
        )
        return job.job_id if job is not None else f"agent-run:{agent_run_id}"
    finally:
        await redis.close()
