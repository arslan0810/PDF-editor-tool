"""Auth endpoint tests — 17 tests covering registration, login, tokens, and profile."""
from __future__ import annotations

import pytest
from httpx import AsyncClient

BASE = "/api/v1/auth"


# ---------------------------------------------------------------------------
# 1. Register
# ---------------------------------------------------------------------------
async def test_register_success(client: AsyncClient):
    resp = await client.post(
        f"{BASE}/register",
        json={"email": "new@example.com", "password": "Test1234!", "full_name": "New User"},
    )
    assert resp.status_code == 201
    body = resp.json()
    assert body["success"] is True
    data = body["data"]
    assert "access_token" in data
    assert "refresh_token" in data
    assert data["user"]["email"] == "new@example.com"


async def test_register_duplicate_email(client: AsyncClient):
    payload = {"email": "dup@example.com", "password": "Test1234!", "full_name": "Dup"}
    await client.post(f"{BASE}/register", json=payload)
    resp = await client.post(f"{BASE}/register", json=payload)
    assert resp.status_code == 409
    assert resp.json()["error_code"] == "EMAIL_ALREADY_EXISTS"


async def test_register_weak_password(client: AsyncClient):
    resp = await client.post(
        f"{BASE}/register",
        json={"email": "weak@example.com", "password": "short", "full_name": "Weak"},
    )
    assert resp.status_code == 422


async def test_register_missing_full_name(client: AsyncClient):
    resp = await client.post(
        f"{BASE}/register",
        json={"email": "noname@example.com", "password": "Test1234!"},
    )
    assert resp.status_code == 422


# ---------------------------------------------------------------------------
# 2. Login
# ---------------------------------------------------------------------------
async def test_login_success(client: AsyncClient, registered_user: dict):
    resp = await client.post(
        f"{BASE}/login",
        json={"email": registered_user["email"], "password": registered_user["password"]},
    )
    assert resp.status_code == 200
    data = resp.json()["data"]
    assert "access_token" in data
    assert "refresh_token" in data


async def test_login_wrong_password(client: AsyncClient, registered_user: dict):
    resp = await client.post(
        f"{BASE}/login",
        json={"email": registered_user["email"], "password": "WrongPass1!"},
    )
    assert resp.status_code == 401
    assert resp.json()["error_code"] == "INVALID_CREDENTIALS"


async def test_login_unknown_email(client: AsyncClient):
    resp = await client.post(
        f"{BASE}/login",
        json={"email": "nobody@example.com", "password": "Test1234!"},
    )
    assert resp.status_code == 401
    assert resp.json()["error_code"] == "INVALID_CREDENTIALS"


# ---------------------------------------------------------------------------
# 3. Logout
# ---------------------------------------------------------------------------
async def test_logout_success(client: AsyncClient, registered_user: dict):
    headers = {"Authorization": f"Bearer {registered_user['access_token']}"}
    resp = await client.post(
        f"{BASE}/logout",
        json={"refresh_token": registered_user["refresh_token"]},
        headers=headers,
    )
    assert resp.status_code == 200
    assert resp.json()["success"] is True


# ---------------------------------------------------------------------------
# 4. Refresh token
# ---------------------------------------------------------------------------
async def test_refresh_token_success(client: AsyncClient, registered_user: dict):
    resp = await client.post(
        f"{BASE}/refresh",
        json={"refresh_token": registered_user["refresh_token"]},
    )
    assert resp.status_code == 200
    data = resp.json()["data"]
    assert "access_token" in data
    assert "refresh_token" in data


async def test_refresh_with_invalid_token(client: AsyncClient):
    resp = await client.post(
        f"{BASE}/refresh",
        json={"refresh_token": "notavalidtoken"},
    )
    assert resp.status_code in (400, 401)
    assert resp.json()["success"] is False


# ---------------------------------------------------------------------------
# 5. Forgot password
# ---------------------------------------------------------------------------
async def test_forgot_password_known_email(client: AsyncClient, registered_user: dict):
    resp = await client.post(
        f"{BASE}/forgot-password",
        json={"email": registered_user["email"]},
    )
    assert resp.status_code == 200
    assert resp.json()["success"] is True


async def test_forgot_password_unknown_email(client: AsyncClient):
    resp = await client.post(
        f"{BASE}/forgot-password",
        json={"email": "ghost@example.com"},
    )
    # Should still return 200 (don't reveal whether email exists)
    assert resp.status_code == 200
    assert resp.json()["success"] is True


# ---------------------------------------------------------------------------
# 9. Get current user
# ---------------------------------------------------------------------------
async def test_get_me_success(client: AsyncClient, registered_user: dict):
    resp = await client.get(
        f"{BASE}/me",
        headers={"Authorization": f"Bearer {registered_user['access_token']}"},
    )
    assert resp.status_code == 200
    data = resp.json()["data"]
    assert data["email"] == registered_user["email"]


async def test_get_me_unauthorized(client: AsyncClient):
    resp = await client.get(f"{BASE}/me")
    assert resp.status_code == 401


# ---------------------------------------------------------------------------
# 10. Update profile
# ---------------------------------------------------------------------------
async def test_update_profile_name(client: AsyncClient, registered_user: dict):
    headers = {"Authorization": f"Bearer {registered_user['access_token']}"}
    resp = await client.patch(
        f"{BASE}/profile",
        data={"full_name": "Updated Name"},
        headers=headers,
    )
    assert resp.status_code == 200
    assert resp.json()["data"]["full_name"] == "Updated Name"


# ---------------------------------------------------------------------------
# 11. Change password
# ---------------------------------------------------------------------------
async def test_change_password_success(client: AsyncClient, registered_user: dict):
    headers = {"Authorization": f"Bearer {registered_user['access_token']}"}
    resp = await client.post(
        f"{BASE}/change-password",
        json={
            "current_password": registered_user["password"],
            "new_password": "NewPass9876!",
        },
        headers=headers,
    )
    assert resp.status_code == 200
    assert resp.json()["success"] is True


async def test_change_password_wrong_current(client: AsyncClient, registered_user: dict):
    headers = {"Authorization": f"Bearer {registered_user['access_token']}"}
    resp = await client.post(
        f"{BASE}/change-password",
        json={"current_password": "WrongCurrent1!", "new_password": "NewPass9876!"},
        headers=headers,
    )
    assert resp.status_code == 401
    assert resp.json()["error_code"] == "INVALID_CREDENTIALS"


# ---------------------------------------------------------------------------
# 12. Delete account
# ---------------------------------------------------------------------------
async def test_delete_account(client: AsyncClient, registered_user: dict):
    headers = {"Authorization": f"Bearer {registered_user['access_token']}"}
    resp = await client.request(
        "DELETE",
        f"{BASE}/account",
        json={"password": registered_user["password"]},
        headers=headers,
    )
    assert resp.status_code == 200
    assert resp.json()["success"] is True

    # Confirm the account is gone
    me_resp = await client.get(f"{BASE}/me", headers=headers)
    assert me_resp.status_code in (401, 404)
