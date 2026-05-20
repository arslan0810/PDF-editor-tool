"""Custom exception types and global exception handlers.

Every error returned by the API uses the standard envelope:
    {"success": false, "error_code": "...", "message": "..."}
"""
from fastapi import FastAPI, Request, status
from fastapi.exceptions import RequestValidationError
from fastapi.responses import JSONResponse
from starlette.exceptions import HTTPException as StarletteHTTPException


class APIError(Exception):
    """Base application error carrying an error_code + HTTP status."""

    def __init__(
        self,
        error_code: str,
        message: str,
        status_code: int = status.HTTP_400_BAD_REQUEST,
    ) -> None:
        self.error_code = error_code
        self.message = message
        self.status_code = status_code
        super().__init__(message)


# --- Convenience factory helpers for common error codes ---------------------

def invalid_pdf(message: str = "The uploaded file is not a valid PDF") -> APIError:
    return APIError("INVALID_PDF", message, status.HTTP_400_BAD_REQUEST)


def invalid_password(message: str = "The provided password is incorrect") -> APIError:
    return APIError("INVALID_PASSWORD", message, status.HTTP_401_UNAUTHORIZED)


def file_too_large(message: str = "File exceeds the 50MB size limit") -> APIError:
    return APIError("FILE_TOO_LARGE", message, status.HTTP_413_REQUEST_ENTITY_TOO_LARGE)


def unsupported_format(message: str = "Unsupported file format") -> APIError:
    return APIError("UNSUPPORTED_FORMAT", message, status.HTTP_400_BAD_REQUEST)


def processing_failed(message: str = "PDF operation failed") -> APIError:
    return APIError("PROCESSING_FAILED", message, status.HTTP_500_INTERNAL_SERVER_ERROR)


def invalid_page_range(message: str = "Page numbers are out of bounds") -> APIError:
    return APIError("INVALID_PAGE_RANGE", message, status.HTTP_400_BAD_REQUEST)


def missing_file(message: str = "No file uploaded") -> APIError:
    return APIError("MISSING_FILE", message, status.HTTP_400_BAD_REQUEST)


def email_already_exists(message: str = "Email is already registered") -> APIError:
    return APIError("EMAIL_ALREADY_EXISTS", message, status.HTTP_409_CONFLICT)


def invalid_credentials(message: str = "Wrong email or password") -> APIError:
    return APIError("INVALID_CREDENTIALS", message, status.HTTP_401_UNAUTHORIZED)


def token_expired(message: str = "Token has expired") -> APIError:
    return APIError("TOKEN_EXPIRED", message, status.HTTP_401_UNAUTHORIZED)


def token_invalid(message: str = "Token is malformed or revoked") -> APIError:
    return APIError("TOKEN_INVALID", message, status.HTTP_401_UNAUTHORIZED)


def account_not_found(message: str = "User does not exist") -> APIError:
    return APIError("ACCOUNT_NOT_FOUND", message, status.HTTP_404_NOT_FOUND)


# --- Handlers ---------------------------------------------------------------

def register_exception_handlers(app: FastAPI) -> None:
    """Attach JSON exception handlers to the FastAPI app."""

    @app.exception_handler(APIError)
    async def _api_error_handler(_: Request, exc: APIError) -> JSONResponse:
        return JSONResponse(
            status_code=exc.status_code,
            content={
                "success": False,
                "error_code": exc.error_code,
                "message": exc.message,
            },
        )

    @app.exception_handler(RequestValidationError)
    async def _validation_handler(_: Request, exc: RequestValidationError) -> JSONResponse:
        first = exc.errors()[0] if exc.errors() else {}
        loc = ".".join(str(p) for p in first.get("loc", []) if p != "body")
        msg = first.get("msg", "Invalid request")
        return JSONResponse(
            status_code=status.HTTP_422_UNPROCESSABLE_ENTITY,
            content={
                "success": False,
                "error_code": "VALIDATION_ERROR",
                "message": f"{loc}: {msg}" if loc else msg,
            },
        )

    @app.exception_handler(StarletteHTTPException)
    async def _http_handler(_: Request, exc: StarletteHTTPException) -> JSONResponse:
        return JSONResponse(
            status_code=exc.status_code,
            content={
                "success": False,
                "error_code": "HTTP_ERROR",
                "message": str(exc.detail),
            },
        )

    @app.exception_handler(Exception)
    async def _unhandled_handler(_: Request, exc: Exception) -> JSONResponse:
        return JSONResponse(
            status_code=status.HTTP_500_INTERNAL_SERVER_ERROR,
            content={
                "success": False,
                "error_code": "INTERNAL_ERROR",
                "message": "An unexpected error occurred",
            },
        )
