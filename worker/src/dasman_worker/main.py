from arq.connections import RedisSettings


async def health_check(ctx: dict) -> str:
    return "ok"


class WorkerSettings:
    redis_settings = RedisSettings(host="redis", port=6379, database=0)
    functions = [health_check]
