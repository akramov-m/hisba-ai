"""FastAPI factory: middleware, error handlers, routers and the OpenAPI (Swagger) metadata."""

from collections.abc import AsyncIterator
from contextlib import asynccontextmanager

from fastapi import FastAPI
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import RedirectResponse

from hisba_ai.config import Settings
from hisba_ai.entrypoints.api.docs import DESCRIPTION, TAGS
from hisba_ai.entrypoints.api.errors import register_error_handlers
from hisba_ai.entrypoints.api.routers import checks, health, meta, promotions
from hisba_ai.entrypoints.container import Container, ServiceContainer


def create_app(settings: Settings, container: ServiceContainer | None = None) -> FastAPI:
    services = container if container is not None else Container(settings, consume_warnings=True)

    @asynccontextmanager
    async def lifespan(app: FastAPI) -> AsyncIterator[None]:
        await services.start()
        try:
            yield
        finally:
            await services.stop()

    app = FastAPI(
        title="Hisba AI",
        version="0.1.0",
        summary="Promotion checks: is the advertised discount real and legal?",
        description=DESCRIPTION,
        openapi_tags=TAGS,
        lifespan=lifespan,
        swagger_ui_parameters={"defaultModelsExpandDepth": 0, "tryItOutEnabled": True},
    )
    app.state.container = services
    app.state.max_upload_bytes = settings.api.max_upload_mb * 1024 * 1024
    app.state.meta = meta.build_meta(settings)

    # The frontend calls this API from the browser and sends `Authorization: Bearer` (axios
    # interceptor in hisba-erp), so that header must be allowed explicitly.
    app.add_middleware(
        CORSMiddleware,
        allow_origins=settings.api.cors_allowed_origins,
        allow_credentials=True,
        allow_methods=["GET", "POST"],
        allow_headers=["Authorization", "Content-Type", "Accept-Language"],
    )
    register_error_handlers(app)

    @app.get("/", include_in_schema=False)
    async def root() -> RedirectResponse:
        return RedirectResponse("/docs")

    app.include_router(checks.router)
    app.include_router(promotions.router)
    app.include_router(meta.router)
    app.include_router(health.router)
    return app
