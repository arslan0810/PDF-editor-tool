"""PDF tool response schemas.

Most PDF requests arrive as multipart/form-data (files + form fields),
so the request bodies are declared inline in the route handlers via Form().
These schemas standardize the JSON responses.
"""
from __future__ import annotations

from pydantic import BaseModel


class PDFFileResponse(BaseModel):
    success: bool = True
    message: str
    file_url: str


class CompressResponse(BaseModel):
    success: bool = True
    message: str = "PDF compressed successfully"
    original_size: str
    compressed_size: str
    file_url: str


class PDFImagesResponse(BaseModel):
    success: bool = True
    message: str = "PDF converted successfully"
    images: list[str]
