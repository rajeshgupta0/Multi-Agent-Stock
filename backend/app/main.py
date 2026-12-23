"""FastAPI application factory."""

from __future__ import annotations

from collections.abc import AsyncIterator
from contextlib import asynccontextmanager

from fastapi import FastAPI
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import RedirectResponse

from app import __version__
from app.api import openapi_docs
from app.api.v1.research import compat_router
from app.api.v1.router import api_router
from app.core.config import Settings, get_settings
from app.core.errors import register_exception_handlers
from app.core.logging import configure_logging
from app.core.middleware import REQUEST_ID_HEADER, RequestIDMiddleware
from app.core.security_headers import SecurityHeadersMiddleware
from app.db.session import get_engine


@asynccontextmanager
async def _lifespan(_: FastAPI) -> AsyncIterator[None]:
    yield
    await get_engine().dispose()


def create_app(settings: Settings | None = None) -> FastAPI:
    # Loading settings here makes the app fail fast on missing/weak secrets.
    settings = settings or get_settings()
    configure_logging(settings.LOG_LEVEL, settings.LOG_JSON)

    app = FastAPI(
        title="StockSage API",
        version=__version__,
        openapi_url="/api/v1/openapi.json",
        docs_url="/api/v1/docs",
        redoc_url=None,
        lifespan=_lifespan,
    )

    app.add_middleware(
        CORSMiddleware,
        allow_origins=settings.cors_origins,
        allow_credentials=True,
        allow_methods=["GET", "POST", "PUT", "PATCH", "DELETE", "OPTIONS"],
        allow_headers=["Authorization", "Content-Type", REQUEST_ID_HEADER],
        max_age=600,
        expose_headers=[REQUEST_ID_HEADER, "Retry-After"],
    )
    app.add_middleware(SecurityHeadersMiddleware, hsts=settings.HSTS_ENABLED)
    # Added last so it is the outermost middleware and wraps CORS + errors.
    app.add_middleware(RequestIDMiddleware)

    register_exception_handlers(app)
    openapi_docs.install(app)

    @app.get("/docs", include_in_schema=False)
    async def _docs() -> RedirectResponse:
        return RedirectResponse("/api/v1/docs")

    app.include_router(api_router, prefix="/api/v1")
    app.include_router(compat_router)
    return app


app = create_app()
