"""One error shape for the whole API: ``{"error": "<code>", "detail": "<reason>"}``.

Domain errors, upload limits and FastAPI's own request validation all go through here, so the
frontend needs exactly one error handler.
"""

from fastapi import FastAPI, Request, status
from fastapi.exceptions import RequestValidationError
from fastapi.responses import JSONResponse

from hisba_ai.domain.errors import (
    ExtractionError,
    HisbaAiError,
    ImageRejectedError,
    NotAPromotionError,
    PromotionNotFoundError,
    UnsupportedCodeError,
    UpstreamError,
)


class UploadTooLargeError(HisbaAiError):
    """The uploaded file exceeds ``api.max_upload_mb`` (an HTTP concern, not a domain one)."""


_STATUS: dict[type[HisbaAiError], tuple[int, str]] = {
    UploadTooLargeError: (status.HTTP_413_CONTENT_TOO_LARGE, "image_too_large"),
    PromotionNotFoundError: (status.HTTP_404_NOT_FOUND, "promotion_not_found"),
    ImageRejectedError: (status.HTTP_422_UNPROCESSABLE_CONTENT, "image_rejected"),
    NotAPromotionError: (status.HTTP_422_UNPROCESSABLE_CONTENT, "not_a_promotion"),
    UnsupportedCodeError: (status.HTTP_422_UNPROCESSABLE_CONTENT, "unsupported_code"),
    ExtractionError: (status.HTTP_502_BAD_GATEWAY, "extraction_failed"),
    UpstreamError: (status.HTTP_502_BAD_GATEWAY, "upstream_failed"),
}


def _error(code: int, name: str, detail: str) -> JSONResponse:
    return JSONResponse(status_code=code, content={"error": name, "detail": detail})


async def _domain_error(_: Request, exc: Exception) -> JSONResponse:
    code, name = next(
        (v for k, v in _STATUS.items() if isinstance(exc, k)),
        (status.HTTP_500_INTERNAL_SERVER_ERROR, "internal_error"),
    )
    return _error(code, name, str(exc))


async def _validation_error(_: Request, exc: Exception) -> JSONResponse:
    assert isinstance(exc, RequestValidationError)
    parts = []
    for err in exc.errors():
        where = ".".join(str(p) for p in err.get("loc", ()) if p != "body")
        parts.append(f"{where}: {err.get('msg', 'invalid')}" if where else err.get("msg", ""))
    return _error(status.HTTP_422_UNPROCESSABLE_CONTENT, "invalid_request", "; ".join(parts))


def register_error_handlers(app: FastAPI) -> None:
    app.add_exception_handler(HisbaAiError, _domain_error)
    app.add_exception_handler(RequestValidationError, _validation_error)
