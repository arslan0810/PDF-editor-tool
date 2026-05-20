"""Error-handling tests — standard envelope, auth guards, validation, rate limiting."""
from __future__ import annotations

import pytest
from httpx import AsyncClient


# ---------------------------------------------------------------------------
# 1. Unknown route → 404 in standard envelope
# ---------------------------------------------------------------------------
async def test_404_unknown_route(client: AsyncClient):
    resp = await client.get("/api/v1/does-not-exist")
    assert resp.status_code == 404
    body = resp.json()
    assert body["success"] is False
    assert "error_code" in body


# ---------------------------------------------------------------------------
# 2. Validation error returns standard envelope
# ---------------------------------------------------------------------------
async def test_validation_error_envelope(client: AsyncClient):
    # Missing required fields → 422 validation error
    resp = await client.post("/api/v1/auth/register", json={"email": "not-an-email"})
    assert resp.status_code == 422
    body = resp.json()
    assert body["success"] is False
    assert body["error_code"] == "VALIDATION_ERROR"
    assert "message" in body


# ---------------------------------------------------------------------------
# 3. Non-PDF upload rejected
# ---------------------------------------------------------------------------
async def test_invalid_pdf_upload(client: AsyncClient, registered_user: dict):
    headers = {"Authorization": f"Bearer {registered_user['access_token']}"}
    resp = await client.post(
        "/api/v1/pdf/split",
        files={"file": ("fake.pdf", b"not a pdf", "application/pdf")},
        data={"pages": "1"},
        headers=headers,
    )
    assert resp.status_code == 400
    assert resp.json()["error_code"] == "INVALID_PDF"


# ---------------------------------------------------------------------------
# 4. Missing Authorization header → 401 (not 500)
# ---------------------------------------------------------------------------
async def test_missing_auth_header(client: AsyncClient, sample_pdf_bytes: bytes):
    resp = await client.post(
        "/api/v1/pdf/split",
        files={"file": ("test.pdf", sample_pdf_bytes, "application/pdf")},
        data={"pages": "1"},
    )
    assert resp.status_code == 401
    body = resp.json()
    assert body["success"] is False


# ---------------------------------------------------------------------------
# 5. Invalid / malformed JWT → 401
# ---------------------------------------------------------------------------
async def test_invalid_token(client: AsyncClient, sample_pdf_bytes: bytes):
    resp = await client.post(
        "/api/v1/pdf/split",
        files={"file": ("test.pdf", sample_pdf_bytes, "application/pdf")},
        data={"pages": "1"},
        headers={"Authorization": "Bearer this.is.not.valid"},
    )
    assert resp.status_code == 401
    body = resp.json()
    assert body["success"] is False


# ---------------------------------------------------------------------------
# 6. Rate limiting returns 429 with standard envelope
# ---------------------------------------------------------------------------
async def test_rate_limit_exceeded(client: AsyncClient):
    """Hit /forgot-password (3/min limit) 4 times → last response is 429."""
    payload = {"email": "ratelimit@example.com"}
    last_resp = None
    for _ in range(4):
        last_resp = await client.post("/api/v1/auth/forgot-password", json=payload)

    assert last_resp is not None
    assert last_resp.status_code == 429
    body = last_resp.json()
    assert body["success"] is False
    assert body["error_code"] == "RATE_LIMIT_EXCEEDED"
