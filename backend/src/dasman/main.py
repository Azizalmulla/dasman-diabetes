from fastapi import FastAPI
from fastapi.middleware.cors import CORSMiddleware

from dasman.api.routers.agent_runs import router as agent_runs_router
from dasman.api.routers.auth import router as auth_router
from dasman.api.routers.datasets import router as datasets_router
from dasman.api.routers.images import router as images_router
from dasman.api.routers.messages import router as messages_router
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
    app.include_router(agent_runs_router, prefix="/api")
    app.include_router(datasets_router, prefix="/api")
    app.include_router(images_router, prefix="/api")

    @app.get("/health", tags=["system"])
    async def health() -> dict[str, str]:
        return {"status": "ok"}

    return app
