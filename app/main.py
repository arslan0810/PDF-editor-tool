"""FastAPI application entry point."""
from __future__ import annotations

import logging
from contextlib import asynccontextmanager

from fastapi import FastAPI, Request
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import JSONResponse
from fastapi.staticfiles import StaticFiles
from slowapi.errors import RateLimitExceeded

from app.api.v1.router import api_router
from app.config import STORAGE_SUBDIRS, settings
from app.core.exceptions import register_exception_handlers
from app.core.limiter import limiter

logging.basicConfig(level=logging.INFO)
logger = logging.getLogger("pdfeditor")


@asynccontextmanager
async def lifespan(_: FastAPI):
    # Create storage directories on startup
    storage_dir = settings.storage_dir
    storage_dir.mkdir(parents=True, exist_ok=True)
    for sub in STORAGE_SUBDIRS:
        (storage_dir / sub).mkdir(parents=True, exist_ok=True)
    logger.info("Storage directories ready at %s", storage_dir)
    yield
    logger.info("Shutting down")


app = FastAPI(
    title="PDF Editor API",
    description="Backend API for the PDF Editor mobile app — auth + 12 PDF tools.",
    version="1.0.0",
    lifespan=lifespan,
)

# Attach rate limiter to app state
app.state.limiter = limiter


# Custom 429 handler that returns the standard JSON envelope
async def _rate_limit_handler(_: Request, exc: RateLimitExceeded) -> JSONResponse:
    return JSONResponse(
        status_code=429,
        content={
            "success": False,
            "error_code": "RATE_LIMIT_EXCEEDED",
            "message": f"Too many requests. Limit: {exc.detail}",
        },
    )


app.add_exception_handler(RateLimitExceeded, _rate_limit_handler)

# CORS — restricted to configured origins.
# Note: browsers reject "*" combined with credentials, so only enable
# credentials when explicit origins are configured.
_allow_wildcard = "*" in settings.CORS_ORIGINS
app.add_middleware(
    CORSMiddleware,
    allow_origins=settings.CORS_ORIGINS,
    allow_credentials=not _allow_wildcard,
    allow_methods=["*"],
    allow_headers=["*"],
)

# Global exception handlers (standard error envelope)
register_exception_handlers(app)

# Serve generated files at /storage
settings.storage_dir.mkdir(parents=True, exist_ok=True)
app.mount("/storage", StaticFiles(directory=str(settings.storage_dir)), name="storage")

# API routes
app.include_router(api_router)


@app.get("/health", tags=["health"])
async def health() -> dict:
    return {"success": True, "message": "PDF Editor API is healthy", "version": "1.0.0"}


@app.get("/", tags=["health"])
async def root() -> dict:
    return {
        "success": True,
        "message": "PDF Editor API",
        "docs": "/docs",
        "health": "/health",
    }
