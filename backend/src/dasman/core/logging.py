from __future__ import annotations

import logging
import time
from collections.abc import Awaitable, Callable
from uuid import uuid4

from fastapi import Request, Response

from dasman.config import Settings

LOGGER_NAME = "dasman"
REQUEST_ID_HEADER = "x-request-id"


def configure_logging(settings: Settings) -> None:
    # Default to INFO everywhere (including local) so we don't accidentally
    # log upstream provider response headers, cookies, project/org ids, etc.
    # via third-party libraries' DEBUG output.
    level = logging.INFO
    logging.basicConfig(
        level=level,
        format="%(asctime)s %(levelname)s %(name)s %(message)s",
    )
    # Quiet down HTTP client internals. They log full requests/responses at
    # DEBUG which would expose OpenAI metadata. WARNING is enough; real
    # provider failures are already surfaced as application errors.
    for noisy in ("httpx", "httpcore", "httpcore.connection", "httpcore.http11", "openai"):
        logging.getLogger(noisy).setLevel(logging.WARNING)


async def request_id_logging_middleware(
    request: Request,
    call_next: Callable[[Request], Awaitable[Response]],
) -> Response:
    request_id = request.headers.get(REQUEST_ID_HEADER) or str(uuid4())
    start = time.perf_counter()
    logger = logging.getLogger(f"{LOGGER_NAME}.request")
    request.state.request_id = request_id
    try:
        response = await call_next(request)
    except Exception:
        logger.exception(
            "request_failed",
            extra={
                "request_id": request_id,
                "method": request.method,
                "path": request.url.path,
            },
        )
        raise
    duration_ms = round((time.perf_counter() - start) * 1000, 2)
    response.headers[REQUEST_ID_HEADER] = request_id
    logger.info(
        "request_completed",
        extra={
            "request_id": request_id,
            "method": request.method,
            "path": request.url.path,
            "status_code": response.status_code,
            "duration_ms": duration_ms,
        },
    )
    return response
