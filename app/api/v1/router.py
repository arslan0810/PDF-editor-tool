"""Aggregate all v1 routers under a single APIRouter."""
from fastapi import APIRouter

from app.api.v1.routes import auth, pdf

api_router = APIRouter(prefix="/api/v1")
api_router.include_router(auth.router)
api_router.include_router(pdf.router)
