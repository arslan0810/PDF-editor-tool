"""Shared PDF helpers: page-range parsing, color conversion, page-count."""
from __future__ import annotations

from pathlib import Path

from pypdf import PdfReader

from app.core.exceptions import invalid_page_range, invalid_pdf


def get_page_count(path: Path) -> int:
    try:
        reader = PdfReader(str(path))
        return len(reader.pages)
    except Exception as exc:  # noqa: BLE001
        raise invalid_pdf(f"Cannot read PDF: {exc}") from exc


def parse_page_spec(spec: str, total_pages: int) -> list[int]:
    """Parse a page spec like '1-5', '1,3,5', '1-3,5,7-9' into a sorted list.

    Returns 1-indexed page numbers. Raises INVALID_PAGE_RANGE on bad input.
    """
    spec = (spec or "").strip()
    if not spec:
        raise invalid_page_range("No pages specified")

    pages: set[int] = set()
    for part in spec.split(","):
        part = part.strip()
        if not part:
            continue
        if "-" in part:
            try:
                start_s, end_s = part.split("-", 1)
                start, end = int(start_s), int(end_s)
            except ValueError as exc:
                raise invalid_page_range(f"Invalid range: '{part}'") from exc
            if start > end:
                start, end = end, start
            pages.update(range(start, end + 1))
        else:
            try:
                pages.add(int(part))
            except ValueError as exc:
                raise invalid_page_range(f"Invalid page number: '{part}'") from exc

    if not pages:
        raise invalid_page_range("No valid pages found")

    out_of_range = [p for p in pages if p < 1 or p > total_pages]
    if out_of_range:
        raise invalid_page_range(
            f"Pages {sorted(out_of_range)} are out of range (document has {total_pages} pages)"
        )

    return sorted(pages)


def hex_to_rgb01(hex_color: str) -> tuple[float, float, float]:
    """Convert '#RRGGBB' to a 0..1 RGB tuple for reportlab."""
    h = (hex_color or "#000000").lstrip("#")
    if len(h) == 3:
        h = "".join(c * 2 for c in h)
    if len(h) != 6:
        h = "000000"
    try:
        r = int(h[0:2], 16) / 255.0
        g = int(h[2:4], 16) / 255.0
        b = int(h[4:6], 16) / 255.0
    except ValueError:
        return (0.0, 0.0, 0.0)
    return (r, g, b)
