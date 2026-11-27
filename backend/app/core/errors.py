"""Typed AppError hierarchy and uniform JSON error handlers."""

from __future__ import annotations

import logging
from typing import Any

from fastapi import FastAPI, Request
from fastapi.exceptions import RequestValidationError
from fastapi.responses import JSONResponse
from starlette.exceptions import HTTPException as StarletteHTTPException

from app.core.logging import redact_obj, redact_text

logger = logging.getLogger(__name__)


class AppError(Exception):
    """Base application exception mapped to the uniform error envelope."""

    def __init__(
        self,
        code: str,
        message: str,
        status_code: int = 400,
        details: dict[str, Any] | None = None,
    ) -> None:
        super().__init__(message)
        self.code = code
        self.message = message
        self.status_code = status_code
        self.details = details or {}


class BadRequestError(AppError):
    def __init__(self, message: str, details: dict[str, Any] | None = None) -> None:
        super().__init__(code="bad_request", message=message, status_code=400, details=details)


class ValidationError(AppError):
    def __init__(self, message: str, details: dict[str, Any] | None = None) -> None:
        super().__init__(code="validation_error", message=message, status_code=422, details=details)


class NotFoundError(AppError):
    def __init__(self, message: str, details: dict[str, Any] | None = None) -> None:
        super().__init__(code="not_found", message=message, status_code=404, details=details)


class ConflictError(AppError):
    def __init__(self, message: str, details: dict[str, Any] | None = None) -> None:
        super().__init__(code="conflict", message=message, status_code=409, details=details)


class PayloadTooLargeError(AppError):
    def __init__(self, message: str, details: dict[str, Any] | None = None) -> None:
        super().__init__(
            code="payload_too_large", message=message, status_code=413, details=details
        )


class ProviderError(AppError):
    def __init__(self, message: str, details: dict[str, Any] | None = None) -> None:
        super().__init__(code="provider_error", message=message, status_code=502, details=details)


class ExternalServiceError(AppError):
    def __init__(self, message: str, details: dict[str, Any] | None = None) -> None:
        super().__init__(
            code="external_service_error", message=message, status_code=502, details=details
        )


class StorageError(AppError):
    def __init__(self, message: str, details: dict[str, Any] | None = None) -> None:
        super().__init__(code="storage_error", message=message, status_code=500, details=details)


def error_envelope(
    code: str, message: str, details: dict[str, Any] | None = None
) -> dict[str, Any]:
    """Build uniform redacted JSON error envelope."""
    return {
        "error": {
            "code": code,
            "message": redact_text(message),
            "details": redact_obj(details or {}),
        }
    }


def _sanitize_validation_errors(errors: list[Any]) -> list[Any]:
    sanitized: list[Any] = []
    for err in errors:
        if isinstance(err, dict):
            item: dict[str, Any] = {}
            loc = err.get("loc", ())
            loc_str = ".".join(str(part) for part in loc).lower()
            for k, v in err.items():
                if k == "ctx" and isinstance(v, dict):
                    item[k] = {ck: redact_text(str(cv)) for ck, cv in v.items()}
                elif k == "input" and any(
                    sec in loc_str for sec in ("api_key", "apikey", "secret", "password", "token")
                ):
                    item[k] = "[REDACTED]" if v else v
                else:
                    item[k] = redact_obj(v)
            sanitized.append(item)
        else:
            sanitized.append(redact_obj(err))
    return sanitized


def register_exception_handlers(app: FastAPI) -> None:
    """Register global exception handlers enforcing the uniform error envelope."""

    @app.exception_handler(AppError)
    async def handle_app_error(_request: Request, exc: AppError) -> JSONResponse:
        return JSONResponse(
            status_code=exc.status_code,
            content=error_envelope(exc.code, exc.message, exc.details),
        )

    @app.exception_handler(RequestValidationError)
    async def handle_validation_error(
        _request: Request, exc: RequestValidationError
    ) -> JSONResponse:
        safe_errors = _sanitize_validation_errors(list(exc.errors()))
        return JSONResponse(
            status_code=422,
            content=error_envelope(
                code="validation_error",
                message="Request validation failed.",
                details={"errors": safe_errors},
            ),
        )

    @app.exception_handler(StarletteHTTPException)
    async def handle_http_exception(
        _request: Request, exc: StarletteHTTPException
    ) -> JSONResponse:
        code = "not_found" if exc.status_code == 404 else f"http_{exc.status_code}"
        message = str(exc.detail) if exc.detail else "HTTP error"
        return JSONResponse(
            status_code=exc.status_code,
            content=error_envelope(code=code, message=message, details={}),
        )

    @app.exception_handler(Exception)
    async def handle_unexpected_error(_request: Request, exc: Exception) -> JSONResponse:
        logger.exception("Unhandled exception: %s", redact_text(str(exc)))
        return JSONResponse(
            status_code=500,
            content=error_envelope(
                code="internal_error",
                message="An unexpected internal error occurred.",
                details={},
            ),
        )
