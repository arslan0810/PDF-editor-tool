"""PDF endpoint tests — covers all 12 tools + 3 utility endpoints."""
from __future__ import annotations

import io
import shutil

import pytest
from httpx import AsyncClient

BASE = "/api/v1/pdf"

# ---------------------------------------------------------------------------
# Helper to build auth headers
# ---------------------------------------------------------------------------


def _auth(registered_user: dict) -> dict:
    return {"Authorization": f"Bearer {registered_user['access_token']}"}


# ---------------------------------------------------------------------------
# Check which optional binaries are available
# ---------------------------------------------------------------------------
_POPPLER_AVAILABLE = bool(shutil.which("pdftoppm") or shutil.which("pdfinfo"))
_TESSERACT_AVAILABLE = bool(shutil.which("tesseract"))

# If POPPLER_PATH is set in config, treat poppler as available too
try:
    from app.config import settings as _cfg

    if _cfg.POPPLER_PATH:
        import os

        _POPPLER_AVAILABLE = os.path.isdir(_cfg.POPPLER_PATH)
    if _cfg.TESSERACT_PATH:
        import os

        _TESSERACT_AVAILABLE = os.path.isfile(_cfg.TESSERACT_PATH)
except Exception:
    pass


# ---------------------------------------------------------------------------
# 1. Merge
# ---------------------------------------------------------------------------
async def test_merge_success(client: AsyncClient, registered_user: dict, sample_pdf_bytes: bytes):
    headers = _auth(registered_user)
    files = [
        ("files", ("a.pdf", sample_pdf_bytes, "application/pdf")),
        ("files", ("b.pdf", sample_pdf_bytes, "application/pdf")),
    ]
    resp = await client.post(f"{BASE}/merge", files=files, headers=headers)
    assert resp.status_code == 200
    body = resp.json()
    assert body["success"] is True
    assert "file_url" in body


async def test_merge_single_file(client: AsyncClient, registered_user: dict, sample_pdf_bytes: bytes):
    headers = _auth(registered_user)
    files = [("files", ("a.pdf", sample_pdf_bytes, "application/pdf"))]
    resp = await client.post(f"{BASE}/merge", files=files, headers=headers)
    assert resp.status_code == 400
    assert resp.json()["error_code"] == "MISSING_FILE"


async def test_merge_unauthenticated(client: AsyncClient, sample_pdf_bytes: bytes):
    files = [
        ("files", ("a.pdf", sample_pdf_bytes, "application/pdf")),
        ("files", ("b.pdf", sample_pdf_bytes, "application/pdf")),
    ]
    resp = await client.post(f"{BASE}/merge", files=files)
    assert resp.status_code == 401


async def test_merge_non_pdf(client: AsyncClient, registered_user: dict):
    headers = _auth(registered_user)
    fake_pdf = b"this is not a PDF"
    files = [
        ("files", ("a.pdf", fake_pdf, "application/pdf")),
        ("files", ("b.pdf", fake_pdf, "application/pdf")),
    ]
    resp = await client.post(f"{BASE}/merge", files=files, headers=headers)
    assert resp.status_code == 400
    assert resp.json()["error_code"] == "INVALID_PDF"


# ---------------------------------------------------------------------------
# 2. Split
# ---------------------------------------------------------------------------
async def test_split_success(client: AsyncClient, registered_user: dict, sample_pdf_bytes: bytes):
    headers = _auth(registered_user)
    resp = await client.post(
        f"{BASE}/split",
        files={"file": ("test.pdf", sample_pdf_bytes, "application/pdf")},
        data={"pages": "1-2"},
        headers=headers,
    )
    assert resp.status_code == 200
    assert resp.json()["success"] is True


async def test_split_invalid_page(client: AsyncClient, registered_user: dict, sample_pdf_bytes: bytes):
    headers = _auth(registered_user)
    resp = await client.post(
        f"{BASE}/split",
        files={"file": ("test.pdf", sample_pdf_bytes, "application/pdf")},
        data={"pages": "999"},
        headers=headers,
    )
    assert resp.status_code == 400
    assert resp.json()["error_code"] == "INVALID_PAGE_RANGE"


# ---------------------------------------------------------------------------
# 3. Compress
# ---------------------------------------------------------------------------
@pytest.mark.parametrize("level", ["low", "medium", "high"])
async def test_compress_levels(
    level: str, client: AsyncClient, registered_user: dict, sample_pdf_bytes: bytes
):
    headers = _auth(registered_user)
    resp = await client.post(
        f"{BASE}/compress",
        files={"file": ("test.pdf", sample_pdf_bytes, "application/pdf")},
        data={"compression_level": level},
        headers=headers,
    )
    assert resp.status_code == 200
    body = resp.json()
    assert body["success"] is True
    assert "file_url" in body
    assert "original_size" in body
    assert "compressed_size" in body


# ---------------------------------------------------------------------------
# 4. Image to PDF
# ---------------------------------------------------------------------------
async def test_image_to_pdf_success(
    client: AsyncClient, registered_user: dict, sample_image_bytes: bytes
):
    headers = _auth(registered_user)
    resp = await client.post(
        f"{BASE}/image-to-pdf",
        files={"images": ("img.png", sample_image_bytes, "image/png")},
        data={"page_size": "A4", "orientation": "portrait"},
        headers=headers,
    )
    assert resp.status_code == 200
    assert resp.json()["success"] is True


async def test_image_to_pdf_invalid_type(client: AsyncClient, registered_user: dict):
    headers = _auth(registered_user)
    resp = await client.post(
        f"{BASE}/image-to-pdf",
        files={"images": ("doc.txt", b"hello", "text/plain")},
        data={"page_size": "A4"},
        headers=headers,
    )
    assert resp.status_code == 400
    assert resp.json()["error_code"] == "UNSUPPORTED_FORMAT"


# ---------------------------------------------------------------------------
# 5. PDF to Image (requires Poppler)
# ---------------------------------------------------------------------------
@pytest.mark.skipif(not _POPPLER_AVAILABLE, reason="Poppler not installed")
async def test_pdf_to_image_success(
    client: AsyncClient, registered_user: dict, sample_pdf_bytes: bytes
):
    headers = _auth(registered_user)
    resp = await client.post(
        f"{BASE}/pdf-to-image",
        files={"file": ("test.pdf", sample_pdf_bytes, "application/pdf")},
        data={"format": "png", "quality": "low"},
        headers=headers,
    )
    assert resp.status_code == 200
    body = resp.json()
    assert body["success"] is True
    assert isinstance(body["images"], list)
    assert len(body["images"]) == 3  # 3-page PDF


# ---------------------------------------------------------------------------
# 6. Watermark
# ---------------------------------------------------------------------------
async def test_watermark_text(client: AsyncClient, registered_user: dict, sample_pdf_bytes: bytes):
    headers = _auth(registered_user)
    resp = await client.post(
        f"{BASE}/watermark",
        files={"file": ("test.pdf", sample_pdf_bytes, "application/pdf")},
        data={"watermark_type": "text", "watermark_text": "CONFIDENTIAL", "opacity": "0.3"},
        headers=headers,
    )
    assert resp.status_code == 200
    assert resp.json()["success"] is True


async def test_watermark_image(
    client: AsyncClient,
    registered_user: dict,
    sample_pdf_bytes: bytes,
    sample_image_bytes: bytes,
):
    headers = _auth(registered_user)
    resp = await client.post(
        f"{BASE}/watermark",
        files={
            "file": ("test.pdf", sample_pdf_bytes, "application/pdf"),
            "watermark_image": ("wm.png", sample_image_bytes, "image/png"),
        },
        data={"watermark_type": "image", "opacity": "0.3"},
        headers=headers,
    )
    assert resp.status_code == 200
    assert resp.json()["success"] is True


# ---------------------------------------------------------------------------
# 7 & 8. Protect / Unlock
# ---------------------------------------------------------------------------
async def test_protect_success(client: AsyncClient, registered_user: dict, sample_pdf_bytes: bytes):
    headers = _auth(registered_user)
    resp = await client.post(
        f"{BASE}/protect",
        files={"file": ("test.pdf", sample_pdf_bytes, "application/pdf")},
        data={"password": "Secret123!"},
        headers=headers,
    )
    assert resp.status_code == 200
    assert "file_url" in resp.json()


async def test_unlock_success(
    client: AsyncClient, registered_user: dict, sample_pdf_bytes: bytes
):
    headers = _auth(registered_user)
    # First protect
    protect_resp = await client.post(
        f"{BASE}/protect",
        files={"file": ("test.pdf", sample_pdf_bytes, "application/pdf")},
        data={"password": "Secret123!"},
        headers=headers,
    )
    assert protect_resp.status_code == 200

    # Download the protected file bytes
    file_url = protect_resp.json()["file_url"]
    path_part = file_url.split("/storage/", 1)[1]

    from app.config import settings

    protected_path = settings.storage_dir / path_part
    protected_bytes = protected_path.read_bytes()

    # Now unlock
    unlock_resp = await client.post(
        f"{BASE}/unlock",
        files={"file": ("protected.pdf", protected_bytes, "application/pdf")},
        data={"password": "Secret123!"},
        headers=headers,
    )
    assert unlock_resp.status_code == 200
    assert unlock_resp.json()["success"] is True


async def test_unlock_wrong_password(
    client: AsyncClient, registered_user: dict, sample_pdf_bytes: bytes
):
    headers = _auth(registered_user)
    # Protect first
    protect_resp = await client.post(
        f"{BASE}/protect",
        files={"file": ("test.pdf", sample_pdf_bytes, "application/pdf")},
        data={"password": "Secret123!"},
        headers=headers,
    )
    file_url = protect_resp.json()["file_url"]
    path_part = file_url.split("/storage/", 1)[1]
    from app.config import settings

    protected_bytes = (settings.storage_dir / path_part).read_bytes()

    resp = await client.post(
        f"{BASE}/unlock",
        files={"file": ("protected.pdf", protected_bytes, "application/pdf")},
        data={"password": "WrongPassword1!"},
        headers=headers,
    )
    assert resp.status_code == 401
    assert resp.json()["error_code"] == "INVALID_PASSWORD"


# ---------------------------------------------------------------------------
# 9. Organize
# ---------------------------------------------------------------------------
async def test_organize_success(
    client: AsyncClient, registered_user: dict, sample_pdf_bytes: bytes
):
    headers = _auth(registered_user)
    resp = await client.post(
        f"{BASE}/organize",
        files={"file": ("test.pdf", sample_pdf_bytes, "application/pdf")},
        data={"page_order": "[3,1,2]"},
        headers=headers,
    )
    assert resp.status_code == 200
    assert resp.json()["success"] is True


# ---------------------------------------------------------------------------
# 10. Sign
# ---------------------------------------------------------------------------
async def test_sign_success(
    client: AsyncClient,
    registered_user: dict,
    sample_pdf_bytes: bytes,
    sample_image_bytes: bytes,
):
    headers = _auth(registered_user)
    resp = await client.post(
        f"{BASE}/sign",
        files={
            "file": ("test.pdf", sample_pdf_bytes, "application/pdf"),
            "signature_image": ("sig.png", sample_image_bytes, "image/png"),
        },
        data={"page": "1", "x": "50", "y": "50", "width": "100", "height": "50"},
        headers=headers,
    )
    assert resp.status_code == 200
    assert resp.json()["success"] is True


# ---------------------------------------------------------------------------
# 11. OCR (requires Tesseract)
# ---------------------------------------------------------------------------
@pytest.mark.skipif(not _TESSERACT_AVAILABLE, reason="Tesseract not installed")
async def test_ocr_success(
    client: AsyncClient, registered_user: dict, sample_image_bytes: bytes
):
    headers = _auth(registered_user)
    resp = await client.post(
        f"{BASE}/ocr",
        files={"image": ("img.png", sample_image_bytes, "image/png")},
        data={"language": "eng", "searchable_pdf": "true"},
        headers=headers,
    )
    assert resp.status_code == 200
    assert resp.json()["success"] is True


# ---------------------------------------------------------------------------
# 12. Edit
# ---------------------------------------------------------------------------
async def test_edit_success(client: AsyncClient, registered_user: dict, sample_pdf_bytes: bytes):
    import json

    headers = _auth(registered_user)
    annotations = json.dumps([{"type": "text", "page": 1, "x": 100, "y": 700, "text": "Hi"}])
    resp = await client.post(
        f"{BASE}/edit",
        files={"file": ("test.pdf", sample_pdf_bytes, "application/pdf")},
        data={"annotations": annotations},
        headers=headers,
    )
    assert resp.status_code == 200
    assert resp.json()["success"] is True


# ---------------------------------------------------------------------------
# 13. Formats (utility)
# ---------------------------------------------------------------------------
async def test_get_formats(client: AsyncClient):
    resp = await client.get(f"{BASE}/formats")
    assert resp.status_code == 200
    data = resp.json()["data"]
    assert "compression_levels" in data
    assert "max_upload_size_mb" in data
    assert data["max_upload_size_mb"] == 50


# ---------------------------------------------------------------------------
# 14. Delete stored file
# ---------------------------------------------------------------------------
async def test_delete_file_success(
    client: AsyncClient, registered_user: dict, sample_pdf_bytes: bytes
):
    headers = _auth(registered_user)
    # Create a file first
    resp = await client.post(
        f"{BASE}/compress",
        files={"file": ("test.pdf", sample_pdf_bytes, "application/pdf")},
        data={"compression_level": "low"},
        headers=headers,
    )
    assert resp.status_code == 200
    file_url = resp.json()["file_url"]

    # Delete it
    del_resp = await client.delete(
        f"{BASE}/file",
        params={"file_url": file_url},
        headers=headers,
    )
    assert del_resp.status_code == 200
    assert del_resp.json()["success"] is True


async def test_delete_file_invalid_url(client: AsyncClient, registered_user: dict):
    headers = _auth(registered_user)
    resp = await client.delete(
        f"{BASE}/file",
        params={"file_url": "http://evil.com/../../etc/passwd"},
        headers=headers,
    )
    assert resp.status_code == 400


async def test_delete_file_not_found(client: AsyncClient, registered_user: dict):
    headers = _auth(registered_user)
    resp = await client.delete(
        f"{BASE}/file",
        params={"file_url": "http://test/storage/merged/nonexistent_file.pdf"},
        headers=headers,
    )
    assert resp.status_code == 400
    assert resp.json()["error_code"] == "MISSING_FILE"


# ---------------------------------------------------------------------------
# 15. Job status stub
# ---------------------------------------------------------------------------
async def test_job_status(client: AsyncClient, registered_user: dict):
    headers = _auth(registered_user)
    resp = await client.get(f"{BASE}/job/abc-123", headers=headers)
    assert resp.status_code == 200
    data = resp.json()["data"]
    assert data["job_id"] == "abc-123"
    assert data["status"] == "done"


async def test_job_status_unauthenticated(client: AsyncClient):
    resp = await client.get(f"{BASE}/job/xyz")
    assert resp.status_code == 401
