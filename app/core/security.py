"""Security utilities: JWT creation/verification and password hashing."""
from __future__ import annotations

import hashlib
import secrets
from datetime import datetime, timedelta, timezone
from typing import Any

import jwt
from passlib.context import CryptContext

from app.config import settings
from app.core.exceptions import token_expired, token_invalid

# bcrypt with cost factor 12
_pwd_context = CryptContext(schemes=["bcrypt"], deprecated="auto", bcrypt__rounds=12)


# --- Password hashing -------------------------------------------------------

def hash_password(plain: str) -> str:
    return _pwd_context.hash(plain)


def verify_password(plain: str, hashed: str) -> bool:
    if not hashed:
        return False
    try:
        return _pwd_context.verify(plain, hashed)
    except ValueError:
        return False


# --- Opaque token hashing (refresh + reset tokens stored as SHA-256) --------

def generate_opaque_token(nbytes: int = 48) -> str:
    """Cryptographically secure URL-safe random token."""
    return secrets.token_urlsafe(nbytes)


def hash_token(token: str) -> str:
    """SHA-256 hash for storing refresh/reset tokens in DB."""
    return hashlib.sha256(token.encode("utf-8")).hexdigest()


# --- JWT access tokens ------------------------------------------------------

def create_access_token(user_id: str, expires_minutes: int | None = None) -> str:
    """Create a signed JWT access token. Payload carries only the user id."""
    expire = datetime.now(timezone.utc) + timedelta(
        minutes=expires_minutes or settings.ACCESS_TOKEN_EXPIRE_MINUTES
    )
    payload: dict[str, Any] = {
        "sub": str(user_id),
        "exp": expire,
        "iat": datetime.now(timezone.utc),
        "type": "access",
    }
    return jwt.encode(payload, settings.SECRET_KEY, algorithm=settings.ALGORITHM)


def decode_access_token(token: str) -> str:
    """Decode and validate a JWT access token. Returns the user id (sub)."""
    try:
        payload = jwt.decode(token, settings.SECRET_KEY, algorithms=[settings.ALGORITHM])
    except jwt.ExpiredSignatureError as exc:
        raise token_expired() from exc
    except jwt.PyJWTError as exc:
        raise token_invalid() from exc

    if payload.get("type") != "access":
        raise token_invalid("Wrong token type")
    sub = payload.get("sub")
    if not sub:
        raise token_invalid("Missing subject")
    return str(sub)


# --- Refresh / reset token expiry helpers -----------------------------------

def refresh_expiry() -> datetime:
    return datetime.now(timezone.utc) + timedelta(days=settings.REFRESH_TOKEN_EXPIRE_DAYS)


def reset_expiry() -> datetime:
    return datetime.now(timezone.utc) + timedelta(minutes=settings.RESET_TOKEN_EXPIRE_MINUTES)
