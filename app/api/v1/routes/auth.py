"""Authentication routes — all 12 endpoints."""
from __future__ import annotations

from pathlib import Path

from fastapi import APIRouter, BackgroundTasks, File, Form, Request, UploadFile, status

from app.config import settings
from app.core.exceptions import invalid_credentials, missing_file, unsupported_format
from app.core.limiter import limiter
from app.core.security import hash_password, verify_password
from app.deps import CurrentUser, DBSession
from app.schemas.auth import (
    AppleSignInRequest,
    ChangePasswordRequest,
    DeleteAccountRequest,
    ForgotPasswordRequest,
    GoogleSignInRequest,
    LoginRequest,
    LogoutRequest,
    RefreshRequest,
    RegisterRequest,
    ResetPasswordRequest,
)
from app.services import auth_service, email_service
from app.utils.file_utils import new_filename, public_url, storage_path

router = APIRouter(prefix="/auth", tags=["auth"])

_ALLOWED_AVATAR = {".jpg", ".jpeg", ".png", ".webp"}


# 1. Register -----------------------------------------------------------------
@router.post("/register", status_code=status.HTTP_201_CREATED)
@limiter.limit("10/minute")
async def register(
    request: Request, payload: RegisterRequest, session: DBSession, background: BackgroundTasks
) -> dict:
    user = await auth_service.register_user(
        session, payload.email, payload.password, payload.full_name
    )
    access, refresh = await auth_service.issue_token_pair(session, user)
    # Send welcome email after the response is returned (non-blocking)
    background.add_task(email_service.send_welcome_email, user.email, user.full_name)
    return {
        "success": True,
        "message": "Registration successful",
        "data": {
            "user": auth_service.user_to_public(user),
            "access_token": access,
            "refresh_token": refresh,
            "token_type": "bearer",
        },
    }


# 2. Login --------------------------------------------------------------------
@router.post("/login")
@limiter.limit("10/minute")
async def login(request: Request, payload: LoginRequest, session: DBSession) -> dict:
    user = await auth_service.authenticate_user(session, payload.email, payload.password)
    access, refresh = await auth_service.issue_token_pair(session, user)
    return {
        "success": True,
        "message": "Login successful",
        "data": {
            "user": auth_service.user_to_public(user),
            "access_token": access,
            "refresh_token": refresh,
            "token_type": "bearer",
        },
    }


# 3. Logout -------------------------------------------------------------------
@router.post("/logout")
@limiter.limit("10/minute")
async def logout(request: Request, payload: LogoutRequest, session: DBSession, user: CurrentUser) -> dict:
    await auth_service.revoke_refresh_token(session, payload.refresh_token)
    return {"success": True, "message": "Logged out successfully"}


# 4. Refresh ------------------------------------------------------------------
@router.post("/refresh")
@limiter.limit("10/minute")
async def refresh_token(request: Request, payload: RefreshRequest, session: DBSession) -> dict:
    access, refresh = await auth_service.rotate_refresh_token(session, payload.refresh_token)
    return {
        "success": True,
        "message": "Token refreshed",
        "data": {
            "access_token": access,
            "refresh_token": refresh,
            "token_type": "bearer",
        },
    }


# 5. Forgot password ----------------------------------------------------------
@router.post("/forgot-password")
@limiter.limit("3/minute")
async def forgot_password(
    request: Request,
    payload: ForgotPasswordRequest,
    session: DBSession,
    background: BackgroundTasks,
) -> dict:
    user = await auth_service.get_user_by_email(session, payload.email)
    if user is not None and not user.is_oauth_user:
        raw = await auth_service.create_reset_token(session, user)
        background.add_task(email_service.send_password_reset_email, user.email, raw)
    # Never reveal whether the email exists
    return {
        "success": True,
        "message": "If this email exists you will receive a reset link",
    }


# 6. Reset password -----------------------------------------------------------
@router.post("/reset-password")
@limiter.limit("10/minute")
async def reset_password(request: Request, payload: ResetPasswordRequest, session: DBSession) -> dict:
    await auth_service.consume_reset_token(session, payload.token, payload.new_password)
    return {"success": True, "message": "Password reset successfully"}


# 7. Google sign-in -----------------------------------------------------------
@router.post("/google")
@limiter.limit("10/minute")
async def google_signin(request: Request, payload: GoogleSignInRequest, session: DBSession) -> dict:
    claims = await auth_service.verify_google_token(payload.id_token)
    user, is_new = await auth_service.get_or_create_oauth_user(
        session,
        provider="google",
        oauth_id=claims.get("sub", ""),
        email=claims.get("email"),
        full_name=claims.get("name"),
        avatar_url=claims.get("picture"),
    )
    access, refresh = await auth_service.issue_token_pair(session, user)
    return {
        "success": True,
        "message": "Google login successful",
        "data": {
            "user": auth_service.user_to_public(user),
            "access_token": access,
            "refresh_token": refresh,
            "token_type": "bearer",
            "is_new_user": is_new,
        },
    }


# 8. Apple sign-in ------------------------------------------------------------
@router.post("/apple")
@limiter.limit("10/minute")
async def apple_signin(request: Request, payload: AppleSignInRequest, session: DBSession) -> dict:
    claims = await auth_service.verify_apple_token(payload.identity_token)
    user, is_new = await auth_service.get_or_create_oauth_user(
        session,
        provider="apple",
        oauth_id=claims.get("sub", ""),
        email=claims.get("email"),
        full_name=payload.full_name,
    )
    access, refresh = await auth_service.issue_token_pair(session, user)
    return {
        "success": True,
        "message": "Apple login successful",
        "data": {
            "user": auth_service.user_to_public(user),
            "access_token": access,
            "refresh_token": refresh,
            "token_type": "bearer",
            "is_new_user": is_new,
        },
    }


# 9. Get current user ---------------------------------------------------------
@router.get("/me")
@limiter.limit("10/minute")
async def get_me(request: Request, user: CurrentUser) -> dict:
    return {"success": True, "data": auth_service.user_to_public(user)}


# 10. Update profile ----------------------------------------------------------
@router.patch("/profile")
@limiter.limit("10/minute")
async def update_profile(
    request: Request,
    session: DBSession,
    user: CurrentUser,
    full_name: str | None = Form(default=None),
    avatar: UploadFile | None = File(default=None),
) -> dict:
    if full_name is not None and full_name.strip():
        user.full_name = full_name.strip()

    if avatar is not None and avatar.filename:
        ext = Path(avatar.filename).suffix.lower()
        if ext not in _ALLOWED_AVATAR:
            raise unsupported_format("Avatar must be JPG, PNG, or WEBP")
        filename = new_filename("avatar", ext.lstrip("."))
        dest = storage_path("avatars", filename)
        dest.parent.mkdir(parents=True, exist_ok=True)
        content = await avatar.read()
        if len(content) > settings.max_upload_bytes:
            from app.core.exceptions import file_too_large

            raise file_too_large()
        with open(dest, "wb") as f:
            f.write(content)
        await avatar.close()
        user.avatar_url = public_url("avatars", filename)

    await session.flush()
    return {
        "success": True,
        "message": "Profile updated successfully",
        "data": auth_service.user_to_public(user),
    }


# 11. Change password ---------------------------------------------------------
@router.post("/change-password")
@limiter.limit("10/minute")
async def change_password(
    request: Request, payload: ChangePasswordRequest, session: DBSession, user: CurrentUser
) -> dict:
    if not user.password_hash or not verify_password(payload.current_password, user.password_hash):
        raise invalid_credentials("Current password is incorrect")
    user.password_hash = hash_password(payload.new_password)
    await auth_service.revoke_all_user_tokens(session, user.id)
    await session.flush()
    return {"success": True, "message": "Password changed successfully"}


# 12. Delete account ----------------------------------------------------------
@router.delete("/account")
@limiter.limit("10/minute")
async def delete_account(
    request: Request, payload: DeleteAccountRequest, session: DBSession, user: CurrentUser
) -> dict:
    if not user.is_oauth_user:
        if not payload.password or not verify_password(payload.password, user.password_hash or ""):
            raise invalid_credentials("Password is incorrect")
    await session.delete(user)  # cascades to tokens
    await session.flush()
    return {"success": True, "message": "Account deleted successfully"}
