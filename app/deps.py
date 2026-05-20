"""Shared FastAPI dependencies: DB session and current-user resolution."""
from __future__ import annotations

from typing import Annotated

from fastapi import Depends
from fastapi.security import HTTPAuthorizationCredentials, HTTPBearer
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.exceptions import account_not_found, token_invalid
from app.core.security import decode_access_token
from app.db.session import get_session
from app.models import User

_bearer = HTTPBearer(auto_error=False)

DBSession = Annotated[AsyncSession, Depends(get_session)]


async def get_current_user(
    session: DBSession,
    credentials: Annotated[HTTPAuthorizationCredentials | None, Depends(_bearer)],
) -> User:
    """Resolve the authenticated user from the Bearer access token."""
    if credentials is None or not credentials.credentials:
        raise token_invalid("Missing authorization token")

    user_id = decode_access_token(credentials.credentials)
    user = await session.get(User, _to_uuid(user_id))
    if user is None or not user.is_active:
        raise account_not_found()
    return user


def _to_uuid(value: str):
    import uuid

    try:
        return uuid.UUID(value)
    except (ValueError, TypeError) as exc:
        raise token_invalid("Malformed subject") from exc


CurrentUser = Annotated[User, Depends(get_current_user)]
