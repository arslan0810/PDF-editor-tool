"""File handling helpers: validation, temp files, cleanup, size formatting."""
from __future__ import annotations

import contextlib
import shutil
import tempfile
import uuid
from pathlib import Path

from fastapi import UploadFile

from app.config import settings
from app.core.exceptions import file_too_large, invalid_pdf, missing_file

_PDF_MAGIC = b"%PDF-"


def storage_path(subdir: str, filename: str) -> Path:
    """Absolute path inside a storage subdirectory."""
    return settings.storage_dir / subdir / filename


def public_url(subdir: str, filename: str) -> str:
    """Public URL for a stored file served via the /storage static mount."""
    base = settings.BASE_URL.rstrip("/")
    return f"{base}/storage/{subdir}/{filename}"


def new_filename(prefix: str, ext: str = "pdf") -> str:
    """Generate a UUID4-based filename (never trust the client filename)."""
    return f"{prefix}_{uuid.uuid4().hex}.{ext}"


def new_dirname() -> str:
    """Generate a UUID4-only directory name (no prefix/extension)."""
    return uuid.uuid4().hex


async def save_upload_to_temp(upload: UploadFile, *, require_pdf: bool = False) -> Path:
    """Persist an UploadFile to a temp file with size + (optional) PDF validation.

    Returns the temp file path. Caller is responsible for cleanup
    (use cleanup_files in a finally block).
    """
    if upload is None or not upload.filename:
        raise missing_file()

    suffix = Path(upload.filename).suffix or ".tmp"
    fd, tmp_name = tempfile.mkstemp(suffix=suffix)
    tmp_path = Path(tmp_name)

    size = 0
    try:
        with open(fd, "wb") as out:
            while True:
                chunk = await upload.read(1024 * 1024)  # 1 MB chunks
                if not chunk:
                    break
                size += len(chunk)
                if size > settings.max_upload_bytes:
                    raise file_too_large()
                out.write(chunk)
    except Exception:
        cleanup_files(tmp_path)
        raise
    finally:
        await upload.close()

    if size == 0:
        cleanup_files(tmp_path)
        raise missing_file("Uploaded file is empty")

    if require_pdf and not is_pdf(tmp_path):
        cleanup_files(tmp_path)
        raise invalid_pdf()

    return tmp_path


def is_pdf(path: Path) -> bool:
    """Check the file starts with the PDF magic header."""
    try:
        with open(path, "rb") as f:
            return f.read(5) == _PDF_MAGIC
    except OSError:
        return False


def cleanup_files(*paths: Path | str | None) -> None:
    """Best-effort deletion of temp files/dirs; never raises."""
    for p in paths:
        if not p:
            continue
        path = Path(p)
        with contextlib.suppress(OSError):
            if path.is_dir():
                shutil.rmtree(path, ignore_errors=True)
            elif path.exists():
                path.unlink()


def human_size(num_bytes: int) -> str:
    """Format a byte count as a human-readable string (e.g. '4.2MB')."""
    value = float(num_bytes)
    for unit in ("B", "KB", "MB", "GB"):
        if value < 1024 or unit == "GB":
            if unit == "B":
                return f"{int(value)}{unit}"
            return f"{value:.1f}{unit}"
        value /= 1024
    return f"{value:.1f}GB"
