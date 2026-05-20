"""Application configuration loaded from environment variables (.env)."""
from functools import lru_cache
from pathlib import Path

from pydantic import Field
from pydantic_settings import BaseSettings, SettingsConfigDict


class Settings(BaseSettings):
    """Strongly-typed application settings."""

    model_config = SettingsConfigDict(
        env_file=".env",
        env_file_encoding="utf-8",
        extra="ignore",
    )

    # Database
    DATABASE_URL: str = "postgresql+asyncpg://admin:secret@localhost:5432/pdfeditor"

    # JWT / Auth
    SECRET_KEY: str = "change-me-in-production-min-32-characters-long"
    ALGORITHM: str = "HS256"
    ACCESS_TOKEN_EXPIRE_MINUTES: int = 15
    REFRESH_TOKEN_EXPIRE_DAYS: int = 30
    RESET_TOKEN_EXPIRE_MINUTES: int = 60

    # OAuth
    GOOGLE_CLIENT_ID: str = ""
    APPLE_TEAM_ID: str = ""
    APPLE_CLIENT_ID: str = ""

    # SMTP / Email
    SMTP_HOST: str = ""
    SMTP_PORT: int = 587
    SMTP_USER: str = ""
    SMTP_PASS: str = ""
    SMTP_FROM: str = "PDF Editor <no-reply@example.com>"

    # App
    BASE_URL: str = "http://localhost:8000"
    MAX_UPLOAD_SIZE_MB: int = 50
    STORAGE_PATH: str = "./storage"
    CORS_ORIGINS: list[str] = Field(default_factory=lambda: ["*"])

    # External binary paths (leave empty to use system PATH)
    # Windows example: POPPLER_PATH=C:\poppler\Library\bin
    POPPLER_PATH: str = ""
    # Windows example: TESSERACT_PATH=C:\Program Files\Tesseract-OCR\tesseract.exe
    TESSERACT_PATH: str = ""

    @property
    def max_upload_bytes(self) -> int:
        return self.MAX_UPLOAD_SIZE_MB * 1024 * 1024

    @property
    def storage_dir(self) -> Path:
        return Path(self.STORAGE_PATH).resolve()


@lru_cache
def get_settings() -> Settings:
    """Cached settings singleton."""
    return Settings()


settings = get_settings()

# Subdirectories created on startup
STORAGE_SUBDIRS = [
    "merged",
    "split",
    "compressed",
    "generated",
    "pdf_to_image",
    "watermark",
    "protected",
    "unlocked",
    "organized",
    "signed",
    "ocr",
    "edited",
    "avatars",
]
