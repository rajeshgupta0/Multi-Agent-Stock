"""Standard error envelope and global exception handlers.

Every error response has the shape::

    {"error": {"code": str, "message": str, "details": any}}
"""

from __future__ import annotations

from http import HTTPStatus
from typing import Any

import structlog
from fastapi import FastAPI, Request
from fastapi.exceptions import RequestValidationError
from fastapi.responses import JSONResponse
from sqlalchemy.exc import InterfaceError, OperationalError
from sqlalchemy.exc import TimeoutError as PoolTimeoutError
from starlette.exceptions import HTTPException as StarletteHTTPException

logger = structlog.get_logger(__name__)


class AppError(Exception):
    """Raise from services/routers to return a standard error response."""

    def __init__(
        self,
        status_code: int,
        code: str,
        message: str,
        details: Any = None,
        headers: dict[str, str] | None = None,
    ) -> None:
        super().__init__(message)
        self.status_code = status_code
        self.code = code
        self.message = message
        self.details = details
        self.headers = headers


def error_body(code: str, message: str, details: Any = None) -> dict[str, Any]:
    return {"error": {"code": code, "message": message, "details": details}}


def error_response(
    status_code: int,
    code: str,
    message: str,
    details: Any = None,
    headers: dict[str, str] | None = None,
) -> JSONResponse:
    return JSONResponse(
        status_code=status_code, content=error_body(code, message, details), headers=headers
    )


def _status_code_name(status_code: int) -> str:
    try:
        return HTTPStatus(status_code).name
    except ValueError:
        return "HTTP_ERROR"


def _clean_validation_errors(errors: list[Any]) -> list[dict[str, Any]]:
    """Make pydantic errors JSON-safe and never echo submitted values (could be a password)."""
    cleaned: list[dict[str, Any]] = []
    for err in errors:
        item: dict[str, Any] = {
            "loc": [str(p) for p in err.get("loc", ())],
            "msg": str(err.get("msg", "")),
            "type": str(err.get("type", "")),
        }
        cleaned.append(item)
    return cleaned


async def _app_error_handler(request: Request, exc: Exception) -> JSONResponse:
    if not isinstance(exc, AppError):
        return await _unhandled_exception_handler(request, exc)
    return error_response(exc.status_code, exc.code, exc.message, exc.details, exc.headers)


async def _http_exception_handler(request: Request, exc: Exception) -> JSONResponse:
    if not isinstance(exc, StarletteHTTPException):
        return await _unhandled_exception_handler(request, exc)
    message = exc.detail if isinstance(exc.detail, str) else _status_code_name(exc.status_code)
    details = None if isinstance(exc.detail, str) else exc.detail
    return error_response(
        exc.status_code,
        _status_code_name(exc.status_code),
        message,
        details,
        dict(exc.headers) if exc.headers else None,
    )


async def _validation_exception_handler(request: Request, exc: Exception) -> JSONResponse:
    if not isinstance(exc, RequestValidationError):
        return await _unhandled_exception_handler(request, exc)
    return error_response(
        422,
        "VALIDATION_ERROR",
        "Request validation failed",
        _clean_validation_errors(list(exc.errors())),
    )


async def _database_unavailable_handler(_: Request, exc: Exception) -> JSONResponse:
    # The driver's message can contain the host and user name, so only the type is logged.
    logger.error("database_unavailable", exc_type=type(exc).__name__)
    return error_response(
        503,
        "DATABASE_UNAVAILABLE",
        "The service cannot reach its database right now. Please try again in a minute.",
        headers={"Retry-After": "30"},
    )


async def _unhandled_exception_handler(_: Request, exc: Exception) -> JSONResponse:
    logger.exception("unhandled_exception", exc_type=type(exc).__name__)
    return error_response(500, "INTERNAL_ERROR", "An unexpected error occurred")


def register_exception_handlers(app: FastAPI) -> None:
    app.add_exception_handler(AppError, _app_error_handler)
    app.add_exception_handler(StarletteHTTPException, _http_exception_handler)
    app.add_exception_handler(RequestValidationError, _validation_exception_handler)
    # asyncpg raises the plain socket error when nothing listens; SQLAlchemy wraps the rest.
    # Provider calls never raise these: they are turned into ProviderError.
    for db_error in (OperationalError, InterfaceError, PoolTimeoutError, ConnectionError):
        app.add_exception_handler(db_error, _database_unavailable_handler)
    app.add_exception_handler(Exception, _unhandled_exception_handler)
