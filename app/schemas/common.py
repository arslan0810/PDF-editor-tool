"""Shared response envelope schemas."""
from __future__ import annotations

from typing import Any

from pydantic import BaseModel


class SuccessResponse(BaseModel):
    success: bool = True
    message: str = "Operation successful"
    data: Any | None = None


class FileURLResponse(BaseModel):
    success: bool = True
    message: str
    file_url: str


class ErrorResponse(BaseModel):
    success: bool = False
    error_code: str
    message: str
