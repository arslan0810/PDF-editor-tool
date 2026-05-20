"""Authentication business logic: register, login, tokens, OAuth verification."""
from __future__ import annotations

import uuid
from datetime import datetime, timezone

import httpx
import jwt
from sqlalchemy import delete, select
from sqlalchemy.ext.asyncio import AsyncSession

from app.config import settings
from app.core.exceptions import (
    account_not_found,
    email_already_exists,
    invalid_credentials,
    token_expired,
    token_invalid,
)
from app.core.security import (
    create_access_token,
    generate_opaque_token,
    hash_password,
    hash_token,
    refresh_expiry,
    reset_expiry,
    verify_password,
)
from app.models import AuthToken, PasswordResetToken, User

GOOGLE_CERTS_URL = "https://www.googleapis.com/oauth2/v3/certs"
GOOGLE_ISSUERS = {"accounts.google.com", "https://accounts.google.com"}
APPLE_JWKS_URL = "https://appleid.apple.com/auth/keys"
APPLE_ISSUER = "https://appleid.apple.com"


# --- Token issuance ---------------------------------------------------------

async def issue_token_pair(session: AsyncSession, user: User) -> tuple[str, str]:
    """Create an access token + a stored refresh token. Returns (access, refresh)."""
    access = create_access_token(str(user.id))
    refresh_raw = generate_opaque_token()
    token = AuthToken(
        user_id=user.id,
        token_hash=hash_token(refresh_raw),
        expires_at=refresh_expiry(),
    )
    session.add(token)
    await session.flush()
    return access, refresh_raw


async def rotate_refresh_token(session: AsyncSession, refresh_raw: str) -> tuple[str, str]:
    """Validate an existing refresh token, rotate it, and return a new pair."""
    token_hash = hash_token(refresh_raw)
    result = await session.execute(
        select(AuthToken).where(AuthToken.token_hash == token_hash)
    )
    token = result.scalar_one_or_none()
    if token is None:
        raise token_invalid("Refresh token not found")

    expires_at = token.expires_at
    if expires_at.tzinfo is None:
        expires_at = expires_at.replace(tzinfo=timezone.utc)
    if expires_at < datetime.now(timezone.utc):
        await session.delete(token)
        raise token_expired("Refresh token expired")

    user = await session.get(User, token.user_id)
    if user is None:
        await session.delete(token)
        raise account_not_found()

    # Rotate: delete old, issue new
    await session.delete(token)
    await session.flush()
    return await issue_token_pair(session, user)


async def revoke_refresh_token(session: AsyncSession, refresh_raw: str) -> None:
    await session.execute(
        delete(AuthToken).where(AuthToken.token_hash == hash_token(refresh_raw))
    )


async def revoke_all_user_tokens(session: AsyncSession, user_id: uuid.UUID) -> None:
    await session.execute(delete(AuthToken).where(AuthToken.user_id == user_id))


# --- Registration & login ---------------------------------------------------

async def register_user(
    session: AsyncSession, email: str, password: str, full_name: str
) -> User:
    email = email.lower().strip()
    existing = await session.execute(select(User).where(User.email == email))
    if existing.scalar_one_or_none() is not None:
        raise email_already_exists()

    user = User(
        email=email,
        password_hash=hash_password(password),
        full_name=full_name.strip(),
        email_verified=False,
    )
    session.add(user)
    await session.flush()
    return user


async def authenticate_user(session: AsyncSession, email: str, password: str) -> User:
    email = email.lower().strip()
    result = await session.execute(select(User).where(User.email == email))
    user = result.scalar_one_or_none()
    # Return the same error regardless of whether the email exists (prevents enumeration)
    if user is None:
        raise invalid_credentials()
    if not user.password_hash or not verify_password(password, user.password_hash):
        raise invalid_credentials()
    if not user.is_active:
        raise invalid_credentials("Account is disabled")
    return user


async def get_user_by_email(session: AsyncSession, email: str) -> User | None:
    result = await session.execute(select(User).where(User.email == email.lower().strip()))
    return result.scalar_one_or_none()


# --- Password reset ----------------------------------------------------------

async def create_reset_token(session: AsyncSession, user: User) -> str:
    raw = generate_opaque_token(32)
    token = PasswordResetToken(
        user_id=user.id,
        token_hash=hash_token(raw),
        expires_at=reset_expiry(),
        used=False,
    )
    session.add(token)
    await session.flush()
    return raw


async def consume_reset_token(session: AsyncSession, raw_token: str, new_password: str) -> User:
    token_hash = hash_token(raw_token)
    result = await session.execute(
        select(PasswordResetToken).where(PasswordResetToken.token_hash == token_hash)
    )
    token = result.scalar_one_or_none()
    if token is None or token.used:
        raise token_invalid("Reset token is invalid or already used")

    expires_at = token.expires_at
    if expires_at.tzinfo is None:
        expires_at = expires_at.replace(tzinfo=timezone.utc)
    if expires_at < datetime.now(timezone.utc):
        raise token_expired("Reset token expired")

    user = await session.get(User, token.user_id)
    if user is None:
        raise account_not_found()

    user.password_hash = hash_password(new_password)
    token.used = True
    await revoke_all_user_tokens(session, user.id)
    await session.flush()
    return user


# --- OAuth: Google -----------------------------------------------------------

async def verify_google_token(id_token: str) -> dict:
    """Verify a Google ID token signature against Google's public JWKS."""
    try:
        async with httpx.AsyncClient(timeout=10) as client:
            resp = await client.get(GOOGLE_CERTS_URL)
            resp.raise_for_status()
            jwks = resp.json()

        unverified = jwt.get_unverified_header(id_token)
        kid = unverified.get("kid")
        key_data = next((k for k in jwks.get("keys", []) if k.get("kid") == kid), None)
        if key_data is None:
            raise token_invalid("Google signing key not found")

        public_key = jwt.algorithms.RSAAlgorithm.from_jwk(key_data)
        payload = jwt.decode(
            id_token,
            public_key,
            algorithms=["RS256"],
            audience=settings.GOOGLE_CLIENT_ID or None,
            options={"verify_aud": bool(settings.GOOGLE_CLIENT_ID)},
        )
    except jwt.ExpiredSignatureError as exc:
        raise token_expired("Google token expired") from exc
    except jwt.PyJWTError as exc:
        raise token_invalid(f"Invalid Google token: {exc}") from exc
    except httpx.HTTPError as exc:
        raise token_invalid("Could not verify Google token") from exc

    if payload.get("iss") not in GOOGLE_ISSUERS:
        raise token_invalid("Invalid Google issuer")
    return payload


async def verify_apple_token(identity_token: str) -> dict:
    """Verify an Apple identity token signature against Apple's public JWKS."""
    try:
        async with httpx.AsyncClient(timeout=10) as client:
            resp = await client.get(APPLE_JWKS_URL)
            resp.raise_for_status()
            jwks = resp.json()

        unverified = jwt.get_unverified_header(identity_token)
        kid = unverified.get("kid")
        key_data = next((k for k in jwks.get("keys", []) if k.get("kid") == kid), None)
        if key_data is None:
            raise token_invalid("Apple signing key not found")

        public_key = jwt.algorithms.RSAAlgorithm.from_jwk(key_data)
        audience = settings.APPLE_CLIENT_ID or None
        payload = jwt.decode(
            identity_token,
            public_key,
            algorithms=["RS256"],
            audience=audience,
            options={"verify_aud": bool(audience)},
        )
    except jwt.ExpiredSignatureError as exc:
        raise token_expired("Apple token expired") from exc
    except jwt.PyJWTError as exc:
        raise token_invalid(f"Invalid Apple token: {exc}") from exc
    except httpx.HTTPError as exc:
        raise token_invalid("Could not verify Apple token") from exc

    if payload.get("iss") != APPLE_ISSUER:
        raise token_invalid("Invalid Apple issuer")
    return payload


async def get_or_create_oauth_user(
    session: AsyncSession,
    *,
    provider: str,
    oauth_id: str,
    email: str | None,
    full_name: str | None,
    avatar_url: str | None = None,
) -> tuple[User, bool]:
    """Find an existing OAuth user (by oauth_id or email) or create one.

    Returns (user, is_new_user).
    """
    # 1. Match by provider + oauth_id
    result = await session.execute(
        select(User).where(User.oauth_provider == provider, User.oauth_id == oauth_id)
    )
    user = result.scalar_one_or_none()
    if user is not None:
        return user, False

    # 2. Match by email (link account)
    if email:
        result = await session.execute(select(User).where(User.email == email.lower().strip()))
        user = result.scalar_one_or_none()
        if user is not None:
            if not user.oauth_provider:
                user.oauth_provider = provider
                user.oauth_id = oauth_id
            await session.flush()
            return user, False

    # 3. Create new
    user = User(
        email=(email or f"{provider}_{oauth_id}@placeholder.local").lower().strip(),
        full_name=full_name,
        avatar_url=avatar_url,
        oauth_provider=provider,
        oauth_id=oauth_id,
        email_verified=True,
    )
    session.add(user)
    await session.flush()
    return user, True


def user_to_public(user: User) -> dict:
    return {
        "id": str(user.id),
        "email": user.email,
        "full_name": user.full_name,
        "avatar_url": user.avatar_url,
        "oauth_provider": user.oauth_provider,
        "created_at": user.created_at if user.created_at else None,
    }
