"""Centralized exception hierarchy and FastAPI exception handlers."""

from datetime import datetime, timezone
from typing import Any

from fastapi import FastAPI, Request, status
from fastapi.exceptions import RequestValidationError
from fastapi.responses import JSONResponse
from starlette.exceptions import HTTPException as StarletteHTTPException

from app.core.logging import get_logger, request_id_ctx

logger = get_logger(__name__)


class AppError(Exception):
    """Base application error carrying HTTP status, machine code, and details."""

    def __init__(
        self,
        message: str,
        *,
        status_code: int = status.HTTP_400_BAD_REQUEST,
        code: str = "APP_ERROR",
        details: Any | None = None,
    ) -> None:
        super().__init__(message)
        self.message = message
        self.status_code = status_code
        self.code = code
        self.details = details


class FileValidationError(AppError):
    """Raised when an uploaded file fails extension, MIME, magic-byte, or content checks."""

    def __init__(self, message: str, *, code: str = "INVALID_FILE", details: Any | None = None) -> None:
        super().__init__(
            message,
            status_code=status.HTTP_400_BAD_REQUEST,
            code=code,
            details=details,
        )


class UnsupportedFileTypeError(AppError):
    """Raised when a file extension or MIME type is not on the allowlist."""

    def __init__(self, message: str, *, details: Any | None = None) -> None:
        super().__init__(
            message,
            status_code=status.HTTP_415_UNSUPPORTED_MEDIA_TYPE,
            code="UNSUPPORTED_MEDIA_TYPE",
            details=details,
        )


class PayloadTooLargeError(AppError):
    """Raised when an uploaded file exceeds configured size limits."""

    def __init__(self, message: str, *, details: Any | None = None) -> None:
        super().__init__(
            message,
            status_code=getattr(status, "HTTP_413_CONTENT_TOO_LARGE", 413),
            code="FILE_TOO_LARGE",
            details=details,
        )


class SecurityError(AppError):
    """Raised on path traversal or unsafe file handling attempts."""

    def __init__(self, message: str, *, details: Any | None = None) -> None:
        super().__init__(
            message,
            status_code=status.HTTP_400_BAD_REQUEST,
            code="SECURITY_VIOLATION",
            details=details,
        )


class NotFoundError(AppError):
    """Raised when a requested resource does not exist."""

    def __init__(self, message: str, *, details: Any | None = None) -> None:
        super().__init__(
            message,
            status_code=status.HTTP_404_NOT_FOUND,
            code="NOT_FOUND",
            details=details,
        )


class DatabaseUnavailableError(AppError):
    """Raised when Neon PostgreSQL is unconfigured or cannot complete an operation."""

    def __init__(self, message: str, *, details: Any | None = None) -> None:
        super().__init__(
            message,
            status_code=status.HTTP_503_SERVICE_UNAVAILABLE,
            code="DATABASE_UNAVAILABLE",
            details=details,
        )


class NotImplementedPhaseError(AppError):
    """Raised by foundation route stubs scheduled for a future development phase."""

    def __init__(self, message: str, *, phase: str, details: dict[str, Any] | None = None) -> None:
        merged_details: dict[str, Any] = {"implementation_phase": phase}
        if details:
            merged_details.update(details)
        super().__init__(
            message,
            status_code=status.HTTP_501_NOT_IMPLEMENTED,
            code="NOT_IMPLEMENTED_PHASE",
            details=merged_details,
        )


def _error_response(
    *,
    status_code: int,
    code: str,
    message: str,
    details: Any | None = None,
) -> JSONResponse:
    return JSONResponse(
        status_code=status_code,
        content={
            "success": False,
            "data": None,
            "message": message,
            "error": {
                "code": code,
                "message": message,
                "details": details,
            },
            "meta": {
                "request_id": request_id_ctx.get(),
                "timestamp": datetime.now(timezone.utc).isoformat(),
                "api_version": "v1",
            },
        },
    )


def register_exception_handlers(app: FastAPI) -> None:
    """Attach standardized JSON exception handlers to the FastAPI application."""

    @app.exception_handler(AppError)
    async def handle_app_error(_request: Request, exc: AppError) -> JSONResponse:
        logger.warning("Handled AppError [%s]: %s", exc.code, exc.message)
        return _error_response(
            status_code=exc.status_code,
            code=exc.code,
            message=exc.message,
            details=exc.details,
        )

    @app.exception_handler(RequestValidationError)
    async def handle_validation_error(_request: Request, exc: RequestValidationError) -> JSONResponse:
        sanitized_errors = [
            {
                "loc": list(err.get("loc", ())),
                "msg": err.get("msg", "Invalid input"),
                "type": err.get("type", "validation_error"),
            }
            for err in exc.errors()
        ]
        return _error_response(
            status_code=status.HTTP_422_UNPROCESSABLE_ENTITY,
            code="VALIDATION_ERROR",
            message="Request validation failed.",
            details=sanitized_errors,
        )

    @app.exception_handler(StarletteHTTPException)
    async def handle_http_error(_request: Request, exc: StarletteHTTPException) -> JSONResponse:
        return _error_response(
            status_code=exc.status_code,
            code=f"HTTP_{exc.status_code}",
            message=str(exc.detail),
        )

    @app.exception_handler(Exception)
    async def handle_unexpected_error(_request: Request, exc: Exception) -> JSONResponse:
        logger.exception("Unhandled server exception: %s", exc.__class__.__name__)
        return _error_response(
            status_code=status.HTTP_500_INTERNAL_SERVER_ERROR,
            code="INTERNAL_SERVER_ERROR",
            message="An unexpected internal error occurred.",
        )
