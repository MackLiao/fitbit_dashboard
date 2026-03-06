import pytest
from httpx import AsyncClient


@pytest.mark.integration
class TestDeviceSetup:
    async def test_set_device(self, client: AsyncClient, auth_headers: dict) -> None:
        resp = await client.post(
            "/api/users/device",
            json={"device_id": "device001"},
            headers=auth_headers,
        )
        assert resp.status_code == 200
        assert resp.json()["device_id"] == "device001"

    async def test_duplicate_device_rejected(
        self, client: AsyncClient, auth_headers: dict
    ) -> None:
        # First user sets device
        await client.post(
            "/api/users/device",
            json={"device_id": "device002"},
            headers=auth_headers,
        )

        # Register second user
        resp = await client.post(
            "/api/auth/register",
            json={"username": "user2", "password": "password123"},
        )
        token2 = resp.json()["access_token"]
        headers2 = {"Authorization": f"Bearer {token2}"}

        # Second user tries same device
        resp = await client.post(
            "/api/users/device",
            json={"device_id": "device002"},
            headers=headers2,
        )
        assert resp.status_code == 409


@pytest.mark.integration
class TestTerminate:
    async def test_terminate_trial(self, client: AsyncClient, auth_headers: dict) -> None:
        # Setup device and fitbit info first
        await client.post(
            "/api/users/device",
            json={"device_id": "device003"},
            headers=auth_headers,
        )

        resp = await client.post("/api/users/terminate", headers=auth_headers)
        assert resp.status_code == 200

        # Verify profile shows cleared data
        resp = await client.get("/api/users/me", headers=auth_headers)
        assert resp.json()["device_id"] == ""
        assert resp.json()["has_fitbit"] is False


@pytest.mark.integration
class TestTrialHistory:
    async def test_get_history_empty(self, client: AsyncClient, auth_headers: dict) -> None:
        resp = await client.get("/api/users/history", headers=auth_headers)
        assert resp.status_code == 200
        assert resp.json() == []
