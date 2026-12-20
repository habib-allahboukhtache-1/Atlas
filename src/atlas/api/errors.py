"""One error shape for the whole API (ADR 014).

Every non-2xx body is ``{"detail": str, "code": str}`` where ``code``
is a stable machine-readable string. Routes raise :class:`ApiError`
(or let the Phase 3/4 exceptions surface); handlers do the mapping.
"""

from __future__ import annotations

from typing import TYPE_CHECKING

from fastapi.exceptions import RequestValidationError
from fastapi.responses import JSONResponse
from starlette.exceptions import HTTPException as StarletteHTTPException

from atlas.query.parser import QuerySyntaxError

if TYPE_CHECKING:
    from fastapi import FastAPI, Request

__all__ = ["ApiError", "register_error_handlers"]

# Stable machine-readable codes. Add here, never inline in routes.
CODE_INVALID_QUERY = "invalid_query"
CODE_NOT_FOUND = "not_found"
CODE_VALIDATION_ERROR = "validation_error"
CODE_INTERNAL_ERROR = "internal_error"
CODE_SEMANTIC_UNAVAILABLE = "semantic_unavailable"


class ApiError(Exception):
    """An error with an HTTP status and a stable code."""

    def __init__(self, status_code: int, code: str, detail: str) -> None:
        super().__init__(detail)
        self.status_code = status_code
        self.code = code
        self.detail = detail


def register_error_handlers(app: FastAPI) -> None:
    """Install the global handlers that produce ``{detail, code}`` bodies."""

    @app.exception_handler(ApiError)
    async def _api_error(_request: Request, exc: ApiError) -> JSONResponse:
        return JSONResponse(
            status_code=exc.status_code, content={"detail": exc.detail, "code": exc.code}
        )

    @app.exception_handler(StarletteHTTPException)
    async def _http_error(_request: Request, exc: StarletteHTTPException) -> JSONResponse:
        code = CODE_NOT_FOUND if exc.status_code == 404 else CODE_VALIDATION_ERROR
        if exc.status_code >= 500:
            code = CODE_INTERNAL_ERROR
        return JSONResponse(
            status_code=exc.status_code,
            content={"detail": str(exc.detail), "code": code},
        )

    @app.exception_handler(QuerySyntaxError)
    async def _query_syntax(_request: Request, exc: QuerySyntaxError) -> JSONResponse:
        return JSONResponse(
            status_code=400, content={"detail": str(exc), "code": CODE_INVALID_QUERY}
        )

    @app.exception_handler(RequestValidationError)
    async def _validation(_request: Request, exc: RequestValidationError) -> JSONResponse:
        errors = exc.errors()
        detail = errors[0]["msg"] if errors else "invalid request"
        return JSONResponse(
            status_code=422, content={"detail": detail, "code": CODE_VALIDATION_ERROR}
        )

    @app.exception_handler(Exception)
    async def _internal(_request: Request, exc: Exception) -> JSONResponse:
        # Honest but non-leaky: the message is logged by the server,
        # the client gets a stable shape.
        return JSONResponse(
            status_code=500,
            content={
                "detail": f"internal error: {type(exc).__name__}",
                "code": CODE_INTERNAL_ERROR,
            },
        )
