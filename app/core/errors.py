"""OpenAI-compatible error model and FastAPI exception handlers."""

from __future__ import annotations

import logging
from collections.abc import Mapping

from fastapi import FastAPI, Request
from fastapi.exceptions import RequestValidationError
from fastapi.responses import JSONResponse
from starlette.exceptions import HTTPException as StarletteHTTPException

from app.schemas.openai import ErrorDetail, ErrorResponse

logger = logging.getLogger(__name__)

_STATUS_TO_TYPE: dict[int, str] = {
    400: "invalid_request_error",
    401: "authentication_error",
    403: "permission_error",
    404: "not_found_error",
    405: "invalid_request_error",
    409: "conflict_error",
    413: "invalid_request_error",
    422: "invalid_request_error",
    429: "rate_limit_error",
    502: "upstream_error",
    503: "service_unavailable_error",
    504: "timeout_error",
}


class TrellisError(Exception):
    status_code: int = 500
    error_type: str = "api_error"
    default_code: str | None = None

    def __init__(
        self,
        message: str,
        *,
        code: str | None = None,
        param: str | None = None,
        headers: Mapping[str, str] | None = None,
    ) -> None:
        super().__init__(message)
        self.message = message
        self.code = code or self.default_code
        self.param = param
        self.headers = dict(headers or {})

    def to_response(self) -> JSONResponse:
        return error_response(
            self.status_code,
            self.message,
            error_type=self.error_type,
            code=self.code,
            param=self.param,
            headers=self.headers,
        )


class InvalidRequestError(TrellisError):
    status_code = 400
    error_type = "invalid_request_error"


class AuthenticationError(TrellisError):
    status_code = 401
    error_type = "authentication_error"
    default_code = "invalid_api_key"


class PermissionDeniedError(TrellisError):
    status_code = 403
    error_type = "permission_error"
    default_code = "permission_denied"


class RateLimitError(TrellisError):
    status_code = 429
    error_type = "rate_limit_error"
    default_code = "rate_limit_exceeded"


class GuardrailViolationError(TrellisError):
    status_code = 400
    error_type = "invalid_request_error"
    default_code = "content_policy_violation"


class UpstreamError(TrellisError):
    status_code = 502
    error_type = "upstream_error"


class UpstreamTimeoutError(TrellisError):
    status_code = 504
    error_type = "timeout_error"


class AllProvidersUnavailableError(TrellisError):
    status_code = 503
    error_type = "service_unavailable_error"
    default_code = "all_providers_unavailable"


def error_response(
    status_code: int,
    message: str,
    *,
    error_type: str | None = None,
    code: str | None = None,
    param: str | None = None,
    headers: Mapping[str, str] | None = None,
) -> JSONResponse:
    body = ErrorResponse(
        error=ErrorDetail(
            message=message,
            type=error_type or _STATUS_TO_TYPE.get(status_code, "api_error"),
            param=param,
            code=code,
        )
    )
    return JSONResponse(status_code=status_code, content=body.model_dump(), headers=headers)


async def _trellis_error_handler(_: Request, exc: Exception) -> JSONResponse:
    assert isinstance(exc, TrellisError)
    if exc.status_code >= 500:
        logger.warning("gateway_error", extra={"error_type": exc.error_type, "code": exc.code})
    return exc.to_response()


async def _validation_error_handler(_: Request, exc: Exception) -> JSONResponse:
    assert isinstance(exc, RequestValidationError)
    errors = exc.errors()
    first = errors[0] if errors else {}
    loc = [str(part) for part in first.get("loc", ()) if part not in ("body", "header", "query")]
    param = ".".join(loc) or None
    detail = first.get("msg", "Invalid request.")
    message = f"Invalid value for '{param}': {detail}" if param else str(detail)
    return error_response(400, message, error_type="invalid_request_error", param=param)


async def _http_error_handler(_: Request, exc: Exception) -> JSONResponse:
    assert isinstance(exc, StarletteHTTPException)
    return error_response(exc.status_code, str(exc.detail), headers=exc.headers)


async def _unhandled_error_handler(_: Request, exc: Exception) -> JSONResponse:
    logger.exception("unhandled_error", exc_info=exc)
    return error_response(500, "Internal server error.", error_type="api_error")


def register_exception_handlers(app: FastAPI) -> None:
    app.add_exception_handler(TrellisError, _trellis_error_handler)
    app.add_exception_handler(RequestValidationError, _validation_error_handler)
    app.add_exception_handler(StarletteHTTPException, _http_error_handler)
    app.add_exception_handler(Exception, _unhandled_error_handler)
