"""PDF tool routes — all 12 endpoints + 3 utility endpoints. All require JWT auth.

Each endpoint:
  1. saves uploads to temp files (with size + PDF validation)
  2. runs the synchronous pdf_service operation
  3. writes output to ./storage/{type}/{uuid}.pdf
  4. cleans up temp files in a finally block
  5. returns the public file URL
"""
from __future__ import annotations

from functools import partial
from pathlib import Path
from urllib.parse import urlparse

from fastapi import APIRouter, File, Form, Query, Request, UploadFile
from starlette.concurrency import run_in_threadpool

from app.config import settings
from app.core.exceptions import missing_file, unsupported_format
from app.core.limiter import limiter
from app.deps import CurrentUser
from app.services import pdf_service
from app.services.pdf_service import parse_json_field
from app.utils.file_utils import (
    cleanup_files,
    human_size,
    new_dirname,
    new_filename,
    public_url,
    save_upload_to_temp,
    storage_path,
)

router = APIRouter(prefix="/pdf", tags=["pdf"])

_ALLOWED_IMAGE = {".jpg", ".jpeg", ".png", ".webp"}


# 1. Merge --------------------------------------------------------------------
@router.post("/merge")
@limiter.limit("30/minute")
async def merge(request: Request, user: CurrentUser, files: list[UploadFile] = File(...)) -> dict:
    if not files or len(files) < 2:
        raise missing_file("Provide at least 2 PDF files to merge")

    temp_paths: list[Path] = []
    try:
        for f in files:
            temp_paths.append(await save_upload_to_temp(f, require_pdf=True))

        filename = new_filename("merged")
        out = storage_path("merged", filename)
        out.parent.mkdir(parents=True, exist_ok=True)
        await run_in_threadpool(pdf_service.merge_pdfs, temp_paths, out)
        return {
            "success": True,
            "message": "PDFs merged successfully",
            "file_url": public_url("merged", filename),
        }
    finally:
        cleanup_files(*temp_paths)


# 2. Split --------------------------------------------------------------------
@router.post("/split")
@limiter.limit("30/minute")
async def split(
    request: Request,
    user: CurrentUser,
    file: UploadFile = File(...),
    pages: str = Form(...),
) -> dict:
    tmp = None
    try:
        tmp = await save_upload_to_temp(file, require_pdf=True)
        filename = new_filename("split")
        out = storage_path("split", filename)
        out.parent.mkdir(parents=True, exist_ok=True)
        await run_in_threadpool(pdf_service.split_pdf, tmp, pages, out)
        return {
            "success": True,
            "message": "PDF split successfully",
            "file_url": public_url("split", filename),
        }
    finally:
        cleanup_files(tmp)


# 3. Compress -----------------------------------------------------------------
@router.post("/compress")
@limiter.limit("30/minute")
async def compress(
    request: Request,
    user: CurrentUser,
    file: UploadFile = File(...),
    compression_level: str = Form("medium"),
) -> dict:
    tmp = None
    try:
        tmp = await save_upload_to_temp(file, require_pdf=True)
        filename = new_filename("compressed")
        out = storage_path("compressed", filename)
        out.parent.mkdir(parents=True, exist_ok=True)
        original, compressed = await run_in_threadpool(pdf_service.compress_pdf, tmp, out, compression_level)
        return {
            "success": True,
            "message": "PDF compressed successfully",
            "original_size": human_size(original),
            "compressed_size": human_size(compressed),
            "file_url": public_url("compressed", filename),
        }
    finally:
        cleanup_files(tmp)


# 4. Image to PDF -------------------------------------------------------------
@router.post("/image-to-pdf")
@limiter.limit("30/minute")
async def image_to_pdf(
    request: Request,
    user: CurrentUser,
    images: list[UploadFile] = File(...),
    page_size: str = Form("A4"),
    orientation: str = Form("portrait"),
) -> dict:
    if not images:
        raise missing_file("Provide at least 1 image")

    temp_paths: list[Path] = []
    try:
        for img in images:
            ext = Path(img.filename or "").suffix.lower()
            if ext not in _ALLOWED_IMAGE:
                raise unsupported_format(f"Unsupported image type: {ext or 'unknown'}")
            temp_paths.append(await save_upload_to_temp(img, require_pdf=False))

        filename = new_filename("image_to_pdf")
        out = storage_path("generated", filename)
        out.parent.mkdir(parents=True, exist_ok=True)
        await run_in_threadpool(pdf_service.images_to_pdf, temp_paths, out, page_size, orientation)
        return {
            "success": True,
            "message": "PDF created successfully",
            "file_url": public_url("generated", filename),
        }
    finally:
        cleanup_files(*temp_paths)


# 5. PDF to Image -------------------------------------------------------------
@router.post("/pdf-to-image")
@limiter.limit("30/minute")
async def pdf_to_image(
    request: Request,
    user: CurrentUser,
    file: UploadFile = File(...),
    format: str = Form("png"),
    quality: str = Form("high"),
) -> dict:
    tmp = None
    try:
        tmp = await save_upload_to_temp(file, require_pdf=True)
        folder = new_dirname()  # uuid-only folder name
        out_dir = storage_path("pdf_to_image", folder)
        names = await run_in_threadpool(pdf_service.pdf_to_images, tmp, out_dir, format, quality)
        urls = [public_url("pdf_to_image", f"{folder}/{n}") for n in names]
        return {
            "success": True,
            "message": "PDF converted successfully",
            "images": urls,
        }
    finally:
        cleanup_files(tmp)


# 6. Watermark ----------------------------------------------------------------
@router.post("/watermark")
@limiter.limit("30/minute")
async def watermark(
    request: Request,
    user: CurrentUser,
    file: UploadFile = File(...),
    watermark_type: str = Form("text"),
    watermark_text: str | None = Form(None),
    watermark_image: UploadFile | None = File(None),
    opacity: float = Form(0.3),
    rotation: float = Form(45.0),
) -> dict:
    tmp = None
    wm_image_tmp = None
    try:
        tmp = await save_upload_to_temp(file, require_pdf=True)
        image_path = None
        if watermark_type == "image":
            if watermark_image is None or not watermark_image.filename:
                raise missing_file("watermark_image is required when watermark_type=image")
            wm_image_tmp = await save_upload_to_temp(watermark_image, require_pdf=False)
            image_path = wm_image_tmp

        filename = new_filename("watermarked")
        out = storage_path("watermark", filename)
        out.parent.mkdir(parents=True, exist_ok=True)
        await run_in_threadpool(
            partial(
                pdf_service.add_watermark,
                tmp, out,
                watermark_type=watermark_type,
                text=watermark_text,
                image_path=image_path,
                opacity=max(0.1, min(1.0, opacity)),
                rotation=rotation,
            )
        )
        return {
            "success": True,
            "message": "Watermark added successfully",
            "file_url": public_url("watermark", filename),
        }
    finally:
        cleanup_files(tmp, wm_image_tmp)


# 7. Protect ------------------------------------------------------------------
@router.post("/protect")
@limiter.limit("30/minute")
async def protect(
    request: Request,
    user: CurrentUser,
    file: UploadFile = File(...),
    password: str = Form(...),
) -> dict:
    tmp = None
    try:
        tmp = await save_upload_to_temp(file, require_pdf=True)
        filename = new_filename("protected")
        out = storage_path("protected", filename)
        out.parent.mkdir(parents=True, exist_ok=True)
        await run_in_threadpool(pdf_service.protect_pdf, tmp, out, password)
        return {
            "success": True,
            "message": "PDF protected successfully",
            "file_url": public_url("protected", filename),
        }
    finally:
        cleanup_files(tmp)


# 8. Unlock -------------------------------------------------------------------
@router.post("/unlock")
@limiter.limit("30/minute")
async def unlock(
    request: Request,
    user: CurrentUser,
    file: UploadFile = File(...),
    password: str = Form(...),
) -> dict:
    tmp = None
    try:
        tmp = await save_upload_to_temp(file, require_pdf=True)
        filename = new_filename("unlocked")
        out = storage_path("unlocked", filename)
        out.parent.mkdir(parents=True, exist_ok=True)
        await run_in_threadpool(pdf_service.unlock_pdf, tmp, out, password)
        return {
            "success": True,
            "message": "PDF unlocked successfully",
            "file_url": public_url("unlocked", filename),
        }
    finally:
        cleanup_files(tmp)


# 9. Organize -----------------------------------------------------------------
@router.post("/organize")
@limiter.limit("30/minute")
async def organize(
    request: Request,
    user: CurrentUser,
    file: UploadFile = File(...),
    page_order: str | None = Form(None),
    rotate_pages: str | None = Form(None),
    delete_pages: str | None = Form(None),
) -> dict:
    tmp = None
    try:
        tmp = await save_upload_to_temp(file, require_pdf=True)
        filename = new_filename("organized")
        out = storage_path("organized", filename)
        out.parent.mkdir(parents=True, exist_ok=True)
        await run_in_threadpool(
            partial(
                pdf_service.organize_pages,
                tmp, out,
                page_order=parse_json_field(page_order, None),
                rotate_pages=parse_json_field(rotate_pages, None),
                delete_pages=parse_json_field(delete_pages, None),
            )
        )
        return {
            "success": True,
            "message": "Pages organized successfully",
            "file_url": public_url("organized", filename),
        }
    finally:
        cleanup_files(tmp)


# 10. Sign --------------------------------------------------------------------
@router.post("/sign")
@limiter.limit("30/minute")
async def sign(
    request: Request,
    user: CurrentUser,
    file: UploadFile = File(...),
    signature_image: UploadFile = File(...),
    page: int = Form(...),
    x: float = Form(...),
    y: float = Form(...),
    width: float = Form(...),
    height: float = Form(...),
) -> dict:
    tmp = None
    sig_tmp = None
    try:
        tmp = await save_upload_to_temp(file, require_pdf=True)
        ext = Path(signature_image.filename or "").suffix.lower()
        if ext not in _ALLOWED_IMAGE:
            raise unsupported_format("Signature must be a PNG, JPG, or WEBP image")
        sig_tmp = await save_upload_to_temp(signature_image, require_pdf=False)

        filename = new_filename("signed")
        out = storage_path("signed", filename)
        out.parent.mkdir(parents=True, exist_ok=True)
        await run_in_threadpool(
            partial(
                pdf_service.add_signature,
                tmp, out, sig_tmp,
                page=page, x=x, y=y, width=width, height=height,
            )
        )
        return {
            "success": True,
            "message": "Signature added successfully",
            "file_url": public_url("signed", filename),
        }
    finally:
        cleanup_files(tmp, sig_tmp)


# 11. OCR ---------------------------------------------------------------------
@router.post("/ocr")
@limiter.limit("30/minute")
async def ocr(
    request: Request,
    user: CurrentUser,
    image: UploadFile = File(...),
    language: str = Form("eng"),
    searchable_pdf: bool = Form(True),
) -> dict:
    img_tmp = None
    try:
        ext = Path(image.filename or "").suffix.lower()
        if ext not in _ALLOWED_IMAGE:
            raise unsupported_format("OCR input must be a JPG, PNG, or WEBP image")
        img_tmp = await save_upload_to_temp(image, require_pdf=False)

        filename = new_filename("searchable")
        out = storage_path("ocr", filename)
        out.parent.mkdir(parents=True, exist_ok=True)
        await run_in_threadpool(
            partial(
                pdf_service.ocr_image_to_pdf,
                img_tmp, out, language=language, searchable=searchable_pdf,
            )
        )
        return {
            "success": True,
            "message": "OCR completed successfully",
            "file_url": public_url("ocr", filename),
        }
    finally:
        cleanup_files(img_tmp)


# 12. Edit --------------------------------------------------------------------
@router.post("/edit")
@limiter.limit("30/minute")
async def edit(
    request: Request,
    user: CurrentUser,
    file: UploadFile = File(...),
    annotations: str = Form(...),
) -> dict:
    tmp = None
    try:
        tmp = await save_upload_to_temp(file, require_pdf=True)
        ann_list = parse_json_field(annotations, [])
        if not isinstance(ann_list, list):
            raise unsupported_format("annotations must be a JSON array")

        filename = new_filename("edited")
        out = storage_path("edited", filename)
        out.parent.mkdir(parents=True, exist_ok=True)
        await run_in_threadpool(pdf_service.edit_pdf, tmp, out, ann_list)
        return {
            "success": True,
            "message": "PDF edited successfully",
            "file_url": public_url("edited", filename),
        }
    finally:
        cleanup_files(tmp)


# 13. Supported formats -------------------------------------------------------
@router.get("/formats")
@limiter.limit("30/minute")
async def get_formats(request: Request) -> dict:
    """Return static information about supported formats and settings."""
    return {
        "success": True,
        "data": {
            "compression_levels": ["low", "medium", "high"],
            "image_formats": ["png", "jpg"],
            "quality_levels": ["low", "medium", "high"],
            "ocr_languages": ["eng", "fra", "deu", "spa", "ita", "por", "chi_sim"],
            "page_sizes": ["A4", "Letter", "fit_to_image"],
            "orientations": ["portrait", "landscape"],
            "watermark_types": ["text", "image"],
            "max_upload_size_mb": settings.MAX_UPLOAD_SIZE_MB,
            "max_upload_size_bytes": settings.max_upload_bytes,
        },
    }


# 14. Delete stored file ------------------------------------------------------
@router.delete("/file")
@limiter.limit("30/minute")
async def delete_file(
    request: Request,
    user: CurrentUser,
    file_url: str = Query(..., description="Public URL of the file to delete"),
) -> dict:
    """Delete a previously generated file from storage."""
    parsed = urlparse(file_url)
    url_path = parsed.path  # e.g. /storage/merged/merged_abc.pdf

    if not url_path.startswith("/storage/"):
        raise unsupported_format("URL does not point to a storage file")

    relative = url_path[len("/storage/"):]  # e.g. merged/merged_abc.pdf

    # Prevent path traversal
    if ".." in relative or relative.startswith("/"):
        raise unsupported_format("Invalid file path")

    target = (settings.storage_dir / relative).resolve()
    storage_resolved = settings.storage_dir.resolve()

    try:
        target.relative_to(storage_resolved)
    except ValueError:
        raise unsupported_format("URL is not within the storage directory")

    if not target.exists():
        raise missing_file("File not found in storage")

    target.unlink()
    return {"success": True, "message": "File deleted successfully"}


# 15. Job status stub ---------------------------------------------------------
@router.get("/job/{job_id}")
@limiter.limit("30/minute")
async def get_job_status(
    request: Request,
    job_id: str,
    user: CurrentUser,
) -> dict:
    """Stub endpoint for async job status (always returns done)."""
    return {
        "success": True,
        "data": {
            "job_id": job_id,
            "status": "done",
        },
    }
