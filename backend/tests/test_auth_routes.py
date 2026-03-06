import pytest
from httpx import AsyncClient


@pytest.mark.integration
class TestRegister:
    async def test_register_success(self, client: AsyncClient) -> None:
        resp = await client.post(
            "/api/auth/register",
            json={"username": "newuser", "password": "password123", "email": "test@wustl.edu"},
        )
        assert resp.status_code == 201
        data = resp.json()
        assert "access_token" in data
        assert "refresh_token" in data
        assert data["token_type"] == "bearer"

    async def test_register_duplicate(self, client: AsyncClient) -> None:
        await client.post(
            "/api/auth/register",
            json={"username": "dupuser", "password": "password123"},
        )
        resp = await client.post(
            "/api/auth/register",
            json={"username": "dupuser", "password": "password456"},
        )
        assert resp.status_code == 409

    async def test_register_short_password(self, client: AsyncClient) -> None:
        resp = await client.post(
            "/api/auth/register",
            json={"username": "shortpw", "password": "12345"},
        )
        assert resp.status_code == 422


@pytest.mark.integration
class TestLogin:
    async def test_login_success(self, client: AsyncClient) -> None:
        # Register first
        await client.post(
            "/api/auth/register",
            json={"username": "loginuser", "password": "password123"},
        )
        resp = await client.post(
            "/api/auth/login",
            json={"username": "loginuser", "password": "password123"},
        )
        assert resp.status_code == 200
        assert "access_token" in resp.json()

    async def test_login_wrong_password(self, client: AsyncClient) -> None:
        await client.post(
            "/api/auth/register",
            json={"username": "wrongpw", "password": "password123"},
        )
        resp = await client.post(
            "/api/auth/login",
            json={"username": "wrongpw", "password": "wrongpassword"},
        )
        assert resp.status_code == 401

    async def test_login_nonexistent_user(self, client: AsyncClient) -> None:
        resp = await client.post(
            "/api/auth/login",
            json={"username": "ghost", "password": "password123"},
        )
        assert resp.status_code == 401


@pytest.mark.integration
class TestRefresh:
    async def test_refresh_success(self, client: AsyncClient) -> None:
        reg = await client.post(
            "/api/auth/register",
            json={"username": "refreshuser", "password": "password123"},
        )
        refresh_token = reg.json()["refresh_token"]

        resp = await client.post(
            "/api/auth/refresh",
            json={"refresh_token": refresh_token},
        )
        assert resp.status_code == 200
        data = resp.json()
        assert "access_token" in data
        assert "refresh_token" in data

    async def test_refresh_invalid_token(self, client: AsyncClient) -> None:
        resp = await client.post(
            "/api/auth/refresh",
            json={"refresh_token": "invalid.token.here"},
        )
        assert resp.status_code == 401


@pytest.mark.integration
class TestMe:
    async def test_get_me(self, client: AsyncClient) -> None:
        reg = await client.post(
            "/api/auth/register",
            json={"username": "meuser", "password": "password123", "email": "me@wustl.edu"},
        )
        token = reg.json()["access_token"]

        resp = await client.get(
            "/api/auth/me",
            headers={"Authorization": f"Bearer {token}"},
        )
        assert resp.status_code == 200
        data = resp.json()
        assert data["username"] == "meuser"
        assert data["email"] == "me@wustl.edu"
        assert data["admin"] is False

    async def test_get_me_no_token(self, client: AsyncClient) -> None:
        resp = await client.get("/api/auth/me")
        assert resp.status_code == 403
