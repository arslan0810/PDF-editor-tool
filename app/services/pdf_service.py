"""All PDF processing logic. Pure functions operating on file paths.

Libraries:
  pypdf      - merge, split, organize, overlay merge, extract
  pikepdf    - compress, encrypt (protect), decrypt (unlock)
  reportlab  - watermark/signature/annotation overlays
  Pillow     - image preprocessing
  img2pdf    - image-to-pdf, OCR fallback wrap
  pdf2image  - pdf-to-image rasterization
  pytesseract+OpenCV - OCR scan
"""
from __future__ import annotations

import io
import json
import math
from pathlib import Path

import pikepdf
from pypdf import PdfReader, PdfWriter
from reportlab.lib.pagesizes import A4, LETTER, landscape
from reportlab.pdfgen import canvas

from app.config import settings
from app.core.exceptions import (
    APIError,
    invalid_password,
    invalid_pdf,
    processing_failed,
    unsupported_format,
)
from app.utils.pdf_utils import get_page_count, hex_to_rgb01, parse_page_spec

# Configure Tesseract binary path if set in settings
if settings.TESSERACT_PATH:
    import pytesseract
    pytesseract.pytesseract.tesseract_cmd = settings.TESSERACT_PATH

PAGE_SIZES = {"A4": A4, "Letter": LETTER, "letter": LETTER}


# ----------------------------------------------------------------------------
# 1. MERGE
# ----------------------------------------------------------------------------

def merge_pdfs(input_paths: list[Path], output_path: Path) -> None:
    writer = PdfWriter()
    try:
        for path in input_paths:
            reader = PdfReader(str(path))
            if reader.is_encrypted:
                raise invalid_pdf(f"'{path.name}' is password-protected; unlock it first")
            for page in reader.pages:
                writer.add_page(page)
        with open(output_path, "wb") as f:
            writer.write(f)
    except APIError:
        raise
    except Exception as exc:  # noqa: BLE001
        raise processing_failed(f"Merge failed: {exc}") from exc


# ----------------------------------------------------------------------------
# 2. SPLIT (extract a set of pages into one new PDF)
# ----------------------------------------------------------------------------

def split_pdf(input_path: Path, pages_spec: str, output_path: Path) -> None:
    total = get_page_count(input_path)
    page_numbers = parse_page_spec(pages_spec, total)
    try:
        reader = PdfReader(str(input_path))
        writer = PdfWriter()
        for num in page_numbers:
            writer.add_page(reader.pages[num - 1])
        with open(output_path, "wb") as f:
            writer.write(f)
    except Exception as exc:  # noqa: BLE001
        raise processing_failed(f"Split failed: {exc}") from exc


# ----------------------------------------------------------------------------
# 3. COMPRESS
# ----------------------------------------------------------------------------

_COMPRESS_DPI = {"low": None, "medium": 150, "high": 72}


def compress_pdf(input_path: Path, output_path: Path, level: str) -> tuple[int, int]:
    """Compress a PDF. Returns (original_bytes, compressed_bytes)."""
    if level not in _COMPRESS_DPI:
        raise unsupported_format(f"Unknown compression level '{level}'")

    original_size = input_path.stat().st_size
    target_dpi = _COMPRESS_DPI[level]

    try:
        with pikepdf.open(str(input_path)) as pdf:
            # Re-compress images for medium/high
            if target_dpi is not None:
                _recompress_images(pdf, target_dpi, level)

            # Drop metadata for medium/high
            if level in ("medium", "high"):
                with pdf.open_metadata() as meta:
                    meta.clear()

            pdf.remove_unreferenced_resources()
            pdf.save(
                str(output_path),
                compress_streams=True,
                object_stream_mode=pikepdf.ObjectStreamMode.generate,
                recompress_flate=True,
                linearize=True,
            )
    except pikepdf.PasswordError as exc:
        raise invalid_pdf("Cannot compress an encrypted PDF; unlock it first") from exc
    except Exception as exc:  # noqa: BLE001
        raise processing_failed(f"Compression failed: {exc}") from exc

    compressed_size = output_path.stat().st_size
    # If compression made it bigger (already-optimized PDF), keep the original
    if compressed_size >= original_size:
        import shutil

        shutil.copyfile(input_path, output_path)
        compressed_size = output_path.stat().st_size
    return original_size, compressed_size


def _recompress_images(pdf: "pikepdf.Pdf", target_dpi: int, level: str) -> None:
    """Downsample + JPEG-recompress raster images embedded in the PDF.

    Updates the image XObject's Width/Height/ColorSpace/BitsPerComponent to stay
    consistent with the new data. Skips images that carry a soft mask (alpha) or
    other structures that JPEG recompression would corrupt.
    """
    from PIL import Image

    quality = 65 if level == "medium" else 40
    for page in pdf.pages:
        try:
            images = page.images
        except Exception:  # noqa: BLE001
            continue
        for name in list(images.keys()):
            try:
                rawimage = images[name]

                # Skip images with transparency / soft masks — recompressing to
                # JPEG would drop the alpha channel and corrupt rendering.
                if "/SMask" in rawimage or "/Mask" in rawimage:
                    continue
                # Skip images that are already JPEG and small (no benefit)
                pdfimage = pikepdf.PdfImage(rawimage)
                pil = pdfimage.as_pil_image()

                if pil.mode not in ("RGB", "L"):
                    pil = pil.convert("RGB")

                # Optional downscale: cap longest edge by a target-DPI heuristic
                max_edge = int(target_dpi * 11)  # ~ for an 8.5x11in page
                if max(pil.size) > max_edge:
                    ratio = max_edge / max(pil.size)
                    new_size = (
                        max(1, int(pil.width * ratio)),
                        max(1, int(pil.height * ratio)),
                    )
                    pil = pil.resize(new_size, Image.LANCZOS)

                buf = io.BytesIO()
                pil.save(buf, format="JPEG", quality=quality, optimize=True)

                # Replace stream data AND keep the image dictionary consistent.
                rawimage.write(buf.getvalue(), filter=pikepdf.Name("/DCTDecode"))
                rawimage.Width = pil.width
                rawimage.Height = pil.height
                rawimage.BitsPerComponent = 8
                rawimage.ColorSpace = (
                    pikepdf.Name("/DeviceRGB")
                    if pil.mode == "RGB"
                    else pikepdf.Name("/DeviceGray")
                )
                # Remove keys that no longer describe the new JPEG data.
                for stale in ("/DecodeParms", "/Decode"):
                    if stale in rawimage:
                        del rawimage[stale]
            except Exception:  # noqa: BLE001
                # Skip images that can't be safely re-encoded (vector masks, etc.)
                continue


# ----------------------------------------------------------------------------
# 4. IMAGE TO PDF
# ----------------------------------------------------------------------------

def images_to_pdf(
    image_paths: list[Path],
    output_path: Path,
    page_size: str = "A4",
    orientation: str = "portrait",
) -> None:
    from PIL import Image

    try:
        rgb_images: list[Image.Image] = []
        for p in image_paths:
            img = Image.open(p)
            if img.mode in ("RGBA", "P", "LA"):
                background = Image.new("RGB", img.size, (255, 255, 255))
                img = img.convert("RGBA")
                background.paste(img, mask=img.split()[-1])
                img = background
            elif img.mode != "RGB":
                img = img.convert("RGB")
            rgb_images.append(img)

        if not rgb_images:
            raise unsupported_format("No valid images provided")

        if page_size == "fit_to_image":
            first, *rest = rgb_images
            first.save(
                str(output_path),
                save_all=True,
                append_images=rest,
                format="PDF",
                resolution=100.0,
            )
            return

        base = PAGE_SIZES.get(page_size, A4)
        if orientation == "landscape":
            base = landscape(base)
        page_w, page_h = base

        c = canvas.Canvas(str(output_path), pagesize=(page_w, page_h))
        margin = 28.0  # ~0.4 inch
        content_w, content_h = page_w - 2 * margin, page_h - 2 * margin
        for img in rgb_images:
            iw, ih = img.size
            scale = min(content_w / iw, content_h / ih)
            dw, dh = iw * scale, ih * scale
            x = margin + (content_w - dw) / 2
            y = margin + (content_h - dh) / 2
            c.drawImage(
                _pil_to_imagereader(img), x, y, width=dw, height=dh,
                preserveAspectRatio=True, mask="auto",
            )
            c.showPage()
        c.save()
    except APIError:
        raise
    except Exception as exc:  # noqa: BLE001
        raise processing_failed(f"Image-to-PDF failed: {exc}") from exc


def _pil_to_imagereader(img):
    from reportlab.lib.utils import ImageReader

    buf = io.BytesIO()
    img.save(buf, format="PNG")
    buf.seek(0)
    return ImageReader(buf)


# ----------------------------------------------------------------------------
# 5. PDF TO IMAGE
# ----------------------------------------------------------------------------

_QUALITY_DPI = {"low": 72, "medium": 150, "high": 300}


def pdf_to_images(
    input_path: Path, output_dir: Path, fmt: str = "png", quality: str = "high"
) -> list[str]:
    """Render each PDF page to an image. Returns list of filenames written."""
    from pdf2image import convert_from_path

    fmt = fmt.lower()
    if fmt not in ("png", "jpg", "jpeg"):
        raise unsupported_format("Format must be png or jpg")
    dpi = _QUALITY_DPI.get(quality, 300)

    output_dir.mkdir(parents=True, exist_ok=True)
    poppler_path = settings.POPPLER_PATH if settings.POPPLER_PATH else None
    try:
        images = convert_from_path(str(input_path), dpi=dpi, poppler_path=poppler_path)
    except Exception as exc:  # noqa: BLE001
        raise processing_failed(f"PDF-to-image failed: {exc}") from exc

    pil_fmt = "JPEG" if fmt in ("jpg", "jpeg") else "PNG"
    ext = "jpg" if fmt in ("jpg", "jpeg") else "png"
    written: list[str] = []
    for i, image in enumerate(images, start=1):
        name = f"page_{i}.{ext}"
        out = output_dir / name
        if pil_fmt == "JPEG" and image.mode != "RGB":
            image = image.convert("RGB")
        image.save(str(out), pil_fmt, quality=92 if pil_fmt == "JPEG" else None)
        written.append(name)
    return written


# ----------------------------------------------------------------------------
# 6. WATERMARK
# ----------------------------------------------------------------------------

def add_watermark(
    input_path: Path,
    output_path: Path,
    *,
    watermark_type: str = "text",
    text: str | None = None,
    image_path: Path | None = None,
    opacity: float = 0.3,
    rotation: float = 45.0,
) -> None:
    try:
        reader = PdfReader(str(input_path))
        if reader.is_encrypted:
            raise invalid_pdf("Cannot watermark an encrypted PDF; unlock it first")
        writer = PdfWriter()

        for page in reader.pages:
            w = float(page.mediabox.width)
            h = float(page.mediabox.height)
            overlay_bytes = _make_watermark_overlay(
                w, h, watermark_type, text, image_path, opacity, rotation
            )
            overlay = PdfReader(io.BytesIO(overlay_bytes))
            page.merge_page(overlay.pages[0])
            writer.add_page(page)

        with open(output_path, "wb") as f:
            writer.write(f)
    except APIError:
        raise
    except Exception as exc:  # noqa: BLE001
        raise processing_failed(f"Watermark failed: {exc}") from exc


def _make_watermark_overlay(
    page_w: float,
    page_h: float,
    watermark_type: str,
    text: str | None,
    image_path: Path | None,
    opacity: float,
    rotation: float,
) -> bytes:
    buf = io.BytesIO()
    c = canvas.Canvas(buf, pagesize=(page_w, page_h))
    c.saveState()
    c.translate(page_w / 2, page_h / 2)
    c.rotate(rotation)

    if watermark_type == "text":
        if not text:
            raise unsupported_format("watermark_text is required for text watermark")
        font_size = max(24, int(min(page_w, page_h) / 8))
        c.setFont("Helvetica-Bold", font_size)
        try:
            c.setFillColorRGB(1, 0, 0, alpha=opacity)
        except TypeError:
            c.setFillColorRGB(1, 0, 0)
        text_w = c.stringWidth(text, "Helvetica-Bold", font_size)
        c.drawString(-text_w / 2, -font_size / 2, text)
    elif watermark_type == "image":
        if not image_path:
            raise unsupported_format("watermark_image is required for image watermark")
        from PIL import Image
        from reportlab.lib.utils import ImageReader

        img = Image.open(image_path).convert("RGBA")
        # Apply opacity to alpha channel
        alpha = img.split()[3].point(lambda a: int(a * opacity))
        img.putalpha(alpha)
        draw_w = page_w * 0.5
        draw_h = draw_w * img.height / img.width
        c.drawImage(
            ImageReader(img), -draw_w / 2, -draw_h / 2,
            width=draw_w, height=draw_h, mask="auto",
        )
    else:
        raise unsupported_format("watermark_type must be 'text' or 'image'")

    c.restoreState()
    c.save()
    return buf.getvalue()


# ----------------------------------------------------------------------------
# 7. PROTECT (encrypt)
# ----------------------------------------------------------------------------

def protect_pdf(input_path: Path, output_path: Path, password: str) -> None:
    try:
        with pikepdf.open(str(input_path)) as pdf:
            pdf.save(
                str(output_path),
                encryption=pikepdf.Encryption(
                    user=password,
                    owner=password,
                    R=6,  # AES-256
                ),
            )
    except pikepdf.PasswordError as exc:
        raise invalid_pdf("PDF is already encrypted; unlock it first") from exc
    except Exception as exc:  # noqa: BLE001
        raise processing_failed(f"Protect failed: {exc}") from exc


# ----------------------------------------------------------------------------
# 8. UNLOCK (decrypt)
# ----------------------------------------------------------------------------

def unlock_pdf(input_path: Path, output_path: Path, password: str) -> None:
    try:
        with pikepdf.open(str(input_path), password=password) as pdf:
            pdf.save(str(output_path))
    except pikepdf.PasswordError as exc:
        raise invalid_password() from exc
    except Exception as exc:  # noqa: BLE001
        raise processing_failed(f"Unlock failed: {exc}") from exc


# ----------------------------------------------------------------------------
# 9. ORGANIZE (delete -> reorder -> rotate)
# ----------------------------------------------------------------------------

_ROTATION = {"right": 90, "left": 270, "flip": 180}


def organize_pages(
    input_path: Path,
    output_path: Path,
    *,
    page_order: list[int] | None = None,
    rotate_pages: list[dict] | None = None,
    delete_pages: list[int] | None = None,
) -> None:
    total = get_page_count(input_path)
    delete_set = set(delete_pages or [])

    for p in delete_set:
        if p < 1 or p > total:
            from app.core.exceptions import invalid_page_range

            raise invalid_page_range(f"delete page {p} out of range (1..{total})")

    try:
        reader = PdfReader(str(input_path))

        # 1. Surviving pages after deletion (1-indexed)
        surviving = [p for p in range(1, total + 1) if p not in delete_set]

        # 2. Reorder
        if page_order:
            valid_order = [p for p in page_order if p in surviving]
            # Append any survivors not mentioned, preserving order
            for p in surviving:
                if p not in valid_order:
                    valid_order.append(p)
            ordered = valid_order
        else:
            ordered = surviving

        # 3. Build rotation map
        rot_map: dict[int, int] = {}
        for entry in rotate_pages or []:
            page_no = int(entry.get("page"))
            direction = str(entry.get("direction", "right"))
            rot_map[page_no] = _ROTATION.get(direction, 90)

        writer = PdfWriter()
        for page_no in ordered:
            page = reader.pages[page_no - 1]
            if page_no in rot_map:
                page = page.rotate(rot_map[page_no])
            writer.add_page(page)

        if len(writer.pages) == 0:
            raise processing_failed("Resulting PDF would have no pages")

        with open(output_path, "wb") as f:
            writer.write(f)
    except APIError:
        raise
    except Exception as exc:  # noqa: BLE001
        raise processing_failed(f"Organize failed: {exc}") from exc


# ----------------------------------------------------------------------------
# 10. SIGN (stamp a signature image)
# ----------------------------------------------------------------------------

def add_signature(
    input_path: Path,
    output_path: Path,
    signature_image: Path,
    *,
    page: int,
    x: float,
    y: float,
    width: float,
    height: float,
) -> None:
    total = get_page_count(input_path)
    if page < 1 or page > total:
        from app.core.exceptions import invalid_page_range

        raise invalid_page_range(f"page {page} out of range (1..{total})")

    try:
        reader = PdfReader(str(input_path))
        writer = PdfWriter()
        for idx, pg in enumerate(reader.pages, start=1):
            if idx == page:
                pw = float(pg.mediabox.width)
                ph = float(pg.mediabox.height)
                overlay_bytes = _make_signature_overlay(
                    pw, ph, signature_image, x, y, width, height
                )
                overlay = PdfReader(io.BytesIO(overlay_bytes))
                pg.merge_page(overlay.pages[0])
            writer.add_page(pg)
        with open(output_path, "wb") as f:
            writer.write(f)
    except Exception as exc:  # noqa: BLE001
        raise processing_failed(f"Signature failed: {exc}") from exc


def _make_signature_overlay(
    page_w: float, page_h: float, sig_path: Path,
    x: float, y: float, width: float, height: float,
) -> bytes:
    from PIL import Image
    from reportlab.lib.utils import ImageReader

    buf = io.BytesIO()
    c = canvas.Canvas(buf, pagesize=(page_w, page_h))
    img = Image.open(sig_path).convert("RGBA")
    c.drawImage(ImageReader(img), x, y, width=width, height=height, mask="auto")
    c.save()
    return buf.getvalue()


# ----------------------------------------------------------------------------
# 11. OCR (scan image -> searchable / plain PDF)
# ----------------------------------------------------------------------------

def ocr_image_to_pdf(
    image_path: Path,
    output_path: Path,
    *,
    language: str = "eng",
    searchable: bool = True,
) -> None:
    try:
        preprocessed = _preprocess_for_ocr(image_path)
        if searchable:
            import pytesseract

            pdf_bytes = pytesseract.image_to_pdf_or_hocr(
                preprocessed, extension="pdf", lang=language
            )
            with open(output_path, "wb") as f:
                f.write(pdf_bytes)
        else:
            import img2pdf

            buf = io.BytesIO()
            preprocessed.save(buf, format="PNG")
            with open(output_path, "wb") as f:
                f.write(img2pdf.convert(buf.getvalue()))
    except Exception as exc:  # noqa: BLE001
        raise processing_failed(f"OCR failed: {exc}") from exc


def _preprocess_for_ocr(image_path: Path):
    """Grayscale + denoise + adaptive threshold + deskew via OpenCV.

    Returns a PIL.Image ready for Tesseract.
    """
    import cv2
    import numpy as np
    from PIL import Image

    img = cv2.imread(str(image_path))
    if img is None:
        raise unsupported_format("Could not read the image file")

    gray = cv2.cvtColor(img, cv2.COLOR_BGR2GRAY)
    gray = cv2.fastNlMeansDenoising(gray, h=10)
    thresh = cv2.adaptiveThreshold(
        gray, 255, cv2.ADAPTIVE_THRESH_GAUSSIAN_C, cv2.THRESH_BINARY, 31, 11
    )

    # Deskew
    coords = np.column_stack(np.where(thresh < 255))
    if coords.size > 0:
        angle = cv2.minAreaRect(coords)[-1]
        if angle < -45:
            angle = -(90 + angle)
        else:
            angle = -angle
        if abs(angle) > 0.1:
            (h, w) = thresh.shape[:2]
            matrix = cv2.getRotationMatrix2D((w / 2, h / 2), angle, 1.0)
            thresh = cv2.warpAffine(
                thresh, matrix, (w, h),
                flags=cv2.INTER_CUBIC, borderMode=cv2.BORDER_REPLICATE,
            )

    return Image.fromarray(thresh)


# ----------------------------------------------------------------------------
# 12. EDIT (annotations: text, highlight, draw)
# ----------------------------------------------------------------------------

def edit_pdf(input_path: Path, output_path: Path, annotations: list[dict]) -> None:
    try:
        reader = PdfReader(str(input_path))
        if reader.is_encrypted:
            raise invalid_pdf("Cannot edit an encrypted PDF; unlock it first")
        total = len(reader.pages)

        # Group annotations by page
        by_page: dict[int, list[dict]] = {}
        for ann in annotations:
            page_no = int(ann.get("page", 1))
            if 1 <= page_no <= total:
                by_page.setdefault(page_no, []).append(ann)

        writer = PdfWriter()
        for idx, page in enumerate(reader.pages, start=1):
            if idx in by_page:
                pw = float(page.mediabox.width)
                ph = float(page.mediabox.height)
                overlay_bytes = _make_annotation_overlay(pw, ph, by_page[idx])
                overlay = PdfReader(io.BytesIO(overlay_bytes))
                page.merge_page(overlay.pages[0])
            writer.add_page(page)

        with open(output_path, "wb") as f:
            writer.write(f)
    except APIError:
        raise
    except Exception as exc:  # noqa: BLE001
        raise processing_failed(f"Edit failed: {exc}") from exc


def _make_annotation_overlay(page_w: float, page_h: float, annotations: list[dict]) -> bytes:
    buf = io.BytesIO()
    c = canvas.Canvas(buf, pagesize=(page_w, page_h))

    for ann in annotations:
        a_type = ann.get("type")
        if a_type == "text":
            r, g, b = hex_to_rgb01(ann.get("color", "#000000"))
            size = float(ann.get("font_size", 12))
            c.setFillColorRGB(r, g, b)
            c.setFont("Helvetica", size)
            c.drawString(float(ann.get("x", 0)), float(ann.get("y", 0)), str(ann.get("text", "")))
        elif a_type == "highlight":
            r, g, b = hex_to_rgb01(ann.get("color", "#FFFF00"))
            try:
                c.setFillColorRGB(r, g, b, alpha=float(ann.get("opacity", 0.4)))
            except TypeError:
                c.setFillColorRGB(r, g, b)
            c.rect(
                float(ann.get("x", 0)), float(ann.get("y", 0)),
                float(ann.get("width", 0)), float(ann.get("height", 0)),
                fill=1, stroke=0,
            )
        elif a_type == "draw":
            r, g, b = hex_to_rgb01(ann.get("color", "#FF0000"))
            c.setStrokeColorRGB(r, g, b)
            c.setLineWidth(float(ann.get("thickness", 2)))
            points = ann.get("points", [])
            if len(points) >= 2:
                path = c.beginPath()
                path.moveTo(float(points[0][0]), float(points[0][1]))
                for pt in points[1:]:
                    path.lineTo(float(pt[0]), float(pt[1]))
                c.drawPath(path, stroke=1, fill=0)
        # Unknown types are ignored gracefully

    c.save()
    return buf.getvalue()


def parse_json_field(raw: str | None, default):
    """Parse a JSON form field, returning default on empty/invalid."""
    if not raw:
        return default
    try:
        return json.loads(raw)
    except (json.JSONDecodeError, TypeError):
        return default
