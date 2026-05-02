from fastapi import FastAPI, Request, status
from fastapi.exceptions import RequestValidationError
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import JSONResponse

from dasman.api.routers.agent_runs import router as agent_runs_router
from dasman.api.routers.auth import router as auth_router
from dasman.api.routers.conversation import router as conversation_router
from dasman.api.routers.datasets import router as datasets_router
from dasman.api.routers.files import router as files_router
from dasman.api.routers.images import router as images_router
from dasman.api.routers.intent import router as intent_router
from dasman.api.routers.messages import router as messages_router
from dasman.api.routers.messages import threads_router
from dasman.api.routers.workspaces import router as workspaces_router
from dasman.config import Settings, get_settings
from dasman.core.logging import configure_logging, request_id_logging_middleware


def create_app(settings: Settings | None = None) -> FastAPI:
    resolved_settings = settings or get_settings()
    resolved_settings.validate_runtime_security()
    configure_logging(resolved_settings)
    app = FastAPI(title=resolved_settings.project_name)
    cors_origins = [
        origin.strip() for origin in resolved_settings.cors_origins.split(",") if origin.strip()
    ]

    app.middleware("http")(request_id_logging_middleware)
    app.add_middleware(
        CORSMiddleware,
        allow_origins=cors_origins,
        allow_credentials=True,
        allow_methods=["*"],
        allow_headers=["*"],
    )
    app.include_router(auth_router, prefix="/api")
    app.include_router(workspaces_router, prefix="/api")
    app.include_router(messages_router, prefix="/api")
    app.include_router(threads_router, prefix="/api")
    app.include_router(agent_runs_router, prefix="/api")
    app.include_router(conversation_router, prefix="/api")
    app.include_router(intent_router, prefix="/api")
    app.include_router(datasets_router, prefix="/api")
    app.include_router(images_router, prefix="/api")
    app.include_router(files_router, prefix="/api")

    if resolved_settings.app_env.lower() == "desktop":
        from dasman.db.bootstrap import bootstrap_desktop_database

        @app.on_event("startup")
        async def _bootstrap_desktop_database() -> None:
            await bootstrap_desktop_database()

    @app.exception_handler(RequestValidationError)
    async def _safe_validation_handler(
        request: Request, exc: RequestValidationError
    ) -> JSONResponse:
        # Strip the raw `input` field from FastAPI/Pydantic errors so oversized
        # or sensitive payloads never echo back to the client.
        safe_errors: list[dict] = []
        for err in exc.errors():
            safe_errors.append(
                {
                    "type": err.get("type"),
                    "loc": err.get("loc"),
                    "msg": err.get("msg"),
                }
            )
        return JSONResponse(
            status_code=status.HTTP_422_UNPROCESSABLE_ENTITY,
            content={"detail": safe_errors},
        )

    @app.get("/health", tags=["system"])
    async def health() -> dict[str, str]:
        return {"status": "ok"}

    return app
