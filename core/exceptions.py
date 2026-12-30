from fastapi import FastAPI, Request
from fastapi.exceptions import RequestValidationError
from fastapi.responses import JSONResponse


def _readable(part: str | int) -> str | int:
    # half an emoji can't be sent back
    return part.encode("utf-8", "replace").decode() if isinstance(part, str) else part


class ApplicationError(Exception):
    def __init__(self, message: str, status_code: int = 500) -> None:
        self.message = message
        self.status_code = status_code
        super().__init__(message)


class LLMClientError(ApplicationError):
    def __init__(self, message: str = "The LLM service is unavailable.") -> None:
        super().__init__(message, status_code=503)


def register_exception_handlers(app: FastAPI) -> None:
    @app.exception_handler(RequestValidationError)
    async def invalid_request_handler(
        request: Request, exc: RequestValidationError
    ) -> JSONResponse:
        # FastAPI would repeat what was sent. That can be a password, or a value that JSON has no
        # way to write, such as NaN.
        errors = [
            {"type": e["type"], "loc": [_readable(part) for part in e["loc"]], "msg": _readable(e["msg"])}
            for e in exc.errors()
        ]
        return JSONResponse(status_code=422, content={"detail": errors})

    @app.exception_handler(ApplicationError)
    async def application_error_handler(
        request: Request, exc: ApplicationError
    ) -> JSONResponse:
        return JSONResponse(
            status_code=exc.status_code,
            content={"detail": exc.message},
            headers=getattr(exc, "headers", None),
        )
