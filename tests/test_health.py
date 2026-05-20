"""Basic smoke tests for the health endpoints."""
from httpx import AsyncClient


async def test_health(client: AsyncClient):
    resp = await client.get("/health")
    assert resp.status_code == 200
    body = resp.json()
    assert body["success"] is True
    assert body["version"] == "1.0.0"


async def test_root(client: AsyncClient):
    resp = await client.get("/")
    assert resp.status_code == 200
    assert resp.json()["success"] is True


async def test_pdf_requires_auth(client: AsyncClient):
    # Merge without a Bearer token should be rejected
    resp = await client.post("/api/v1/pdf/merge")
    assert resp.status_code in (401, 403, 422)
