"""Shared test fixtures and test-database configuration."""
from __future__ import annotations

import asyncio
import io

import pytest
import pytest_asyncio
from httpx import ASGITransport, AsyncClient
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker, create_async_engine
from sqlalchemy.pool import NullPool

# ---------------------------------------------------------------------------
# Test database — NullPool avoids asyncpg connection/event-loop binding issues
# ---------------------------------------------------------------------------
TEST_DATABASE_URL = "postgresql+asyncpg://admin:secret@127.0.0.1:5432/pdfeditor_test"

test_engine = create_async_engine(
    TEST_DATABASE_URL,
    echo=False,
    poolclass=NullPool,  # Each operation gets a fresh connection → no stale-loop issues
)
TestSessionLocal = async_sessionmaker(
    bind=test_engine,
    class_=AsyncSession,
    expire_on_commit=False,
    autoflush=False,
)


async def _override_get_session():
    async with TestSessionLocal() as session:
        try:
            yield session
            await session.commit()
        except Exception:
            await session.rollback()
            raise


# ---------------------------------------------------------------------------
# Override DB session dependency BEFORE any test imports trigger app startup
# ---------------------------------------------------------------------------
from app.db.session import get_session  # noqa: E402
from app.main import app  # noqa: E402

app.dependency_overrides[get_session] = _override_get_session


# ---------------------------------------------------------------------------
# Async helpers — each called via asyncio.run() in sync fixtures
# ---------------------------------------------------------------------------
async def _create_tables() -> None:
    from app.db.base import Base
    import app.models  # noqa: F401 — registers all ORM models

    async with test_engine.begin() as conn:
        await conn.run_sync(Base.metadata.create_all)


async def _drop_tables() -> None:
    from app.db.base import Base

    async with test_engine.begin() as conn:
        await conn.run_sync(Base.metadata.drop_all)


async def _truncate_tables() -> None:
    from app.db.base import Base
    from sqlalchemy import text

    async with test_engine.begin() as conn:
        tables = ", ".join(
            f'"{t.name}"' for t in reversed(Base.metadata.sorted_tables)
        )
        if tables:
            await conn.execute(text(f"TRUNCATE TABLE {tables} RESTART IDENTITY CASCADE"))


# ---------------------------------------------------------------------------
# Session-scoped (sync) setup: create tables once, drop at end
# ---------------------------------------------------------------------------
@pytest.fixture(scope="session", autouse=True)
def setup_test_db():
    asyncio.run(_create_tables())
    yield
    asyncio.run(_drop_tables())


# ---------------------------------------------------------------------------
# Per-test cleanup (sync) — runs after EVERY test (sync or async)
# ---------------------------------------------------------------------------
@pytest.fixture(autouse=True)
def clean_db():
    """Truncate all tables after each test; uses a fresh event loop each time."""
    yield
    asyncio.run(_truncate_tables())


@pytest.fixture(autouse=True)
def reset_rate_limits():
    """Reset in-memory rate-limit counters between tests."""
    from app.core.limiter import limiter

    limiter._storage.reset()
    yield


# ---------------------------------------------------------------------------
# Async HTTP client
# ---------------------------------------------------------------------------
@pytest_asyncio.fixture
async def client():
    """Async HTTP client wired directly to the FastAPI app (no server needed)."""
    async with AsyncClient(
        transport=ASGITransport(app=app), base_url="http://test"
    ) as c:
        yield c


@pytest_asyncio.fixture
async def registered_user(client: AsyncClient):
    """Register a fresh test user and return credentials."""
    resp = await client.post(
        "/api/v1/auth/register",
        json={
            "email": "testuser@example.com",
            "password": "Test1234!",
            "full_name": "Test User",
        },
    )
    assert resp.status_code == 201, resp.text
    data = resp.json()["data"]
    return {
        "email": "testuser@example.com",
        "password": "Test1234!",
        "user": data["user"],
        "access_token": data["access_token"],
        "refresh_token": data["refresh_token"],
    }


@pytest.fixture
def sample_pdf_bytes() -> bytes:
    """Generate a minimal 3-page PDF in memory using reportlab."""
    from reportlab.lib.pagesizes import A4
    from reportlab.pdfgen import canvas as rl_canvas

    buf = io.BytesIO()
    c = rl_canvas.Canvas(buf, pagesize=A4)
    for i in range(3):
        c.drawString(100, 700, f"Test PDF — Page {i + 1}")
        c.showPage()
    c.save()
    return buf.getvalue()


@pytest.fixture
def sample_image_bytes() -> bytes:
    """Generate a small PNG image in memory using Pillow."""
    from PIL import Image

    buf = io.BytesIO()
    img = Image.new("RGB", (200, 200), color=(100, 150, 200))
    img.save(buf, format="PNG")
    return buf.getvalue()
