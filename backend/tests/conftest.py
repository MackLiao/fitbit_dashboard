import asyncio
from collections.abc import AsyncIterator
from unittest.mock import patch

import pytest
from httpx import ASGITransport, AsyncClient
from mongomock_motor import AsyncMongoMockClient

import app.database as db_module
from app.main import app

# Module-level reference so tests can access the mock db
_current_mock_db = None


def get_test_database():
    """Call this from tests to get the current mock database."""
    return _current_mock_db


@pytest.fixture(scope="session")
def event_loop():
    loop = asyncio.new_event_loop()
    yield loop
    loop.close()


def _make_mock_get_database(db):
    def mock_get_database():
        return db
    return mock_get_database


@pytest.fixture()
async def mock_db() -> AsyncIterator[None]:
    global _current_mock_db
    client = AsyncMongoMockClient()
    db = client["fitbit_ccp_test"]
    _current_mock_db = db
    mock_fn = _make_mock_get_database(db)

    # Patch everywhere get_database is imported
    patches = [
        patch.object(db_module, "get_database", mock_fn),
        patch("app.dependencies.get_database", mock_fn),
        patch("app.routers.auth.get_database", mock_fn),
        patch("app.repositories.user_repo.get_database", mock_fn),
        patch("app.repositories.intraday_repo.get_database", mock_fn),
        patch("app.repositories.summary_repo.get_database", mock_fn),
        patch("app.repositories.sleep_repo.get_database", mock_fn),
        patch("app.repositories.trial_repo.get_database", mock_fn),
        patch("app.repositories.request_history_repo.get_database", mock_fn),
    ]
    for p in patches:
        p.start()
    yield
    for p in patches:
        p.stop()
    _current_mock_db = None


@pytest.fixture()
async def client(mock_db: None) -> AsyncIterator[AsyncClient]:
    transport = ASGITransport(app=app)
    async with AsyncClient(transport=transport, base_url="http://test") as ac:
        yield ac


@pytest.fixture()
async def auth_headers(client: AsyncClient) -> dict[str, str]:
    """Register a test user and return auth headers."""
    resp = await client.post(
        "/api/auth/register",
        json={"username": "testuser", "password": "password123", "email": "test@wustl.edu"},
    )
    token = resp.json()["access_token"]
    return {"Authorization": f"Bearer {token}"}


@pytest.fixture()
async def admin_headers(client: AsyncClient, mock_db: None) -> dict[str, str]:
    """Register an admin user and return auth headers."""
    resp = await client.post(
        "/api/auth/register",
        json={"username": "admin", "password": "password123", "email": "admin@wustl.edu"},
    )

    # Promote to admin directly in DB
    db = get_test_database()
    await db["user"].update_one({"username": "admin"}, {"$set": {"admin": True}})

    # Re-login to get token with admin flag
    resp = await client.post(
        "/api/auth/login",
        json={"username": "admin", "password": "password123"},
    )
    token = resp.json()["access_token"]
    return {"Authorization": f"Bearer {token}"}
