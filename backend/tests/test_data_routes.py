import pytest
from httpx import AsyncClient

from tests.conftest import get_test_database


@pytest.mark.integration
class TestIntradayRoutes:
    async def test_get_intraday_empty(
        self, client: AsyncClient, auth_headers: dict
    ) -> None:
        resp = await client.get(
            "/api/intraday/intradayStep/6YYJTG/2024-01-15",
            headers=auth_headers,
        )
        assert resp.status_code == 200
        assert resp.json()["data"] == {}

    async def test_get_intraday_with_data(
        self, client: AsyncClient, auth_headers: dict, mock_db: None
    ) -> None:
        db = get_test_database()
        await db["intradayStep"].insert_one({
            "user_id": "6YYJTG",
            "date": "2024-01-15",
            "data": {"activities-steps-intraday": {"dataset": [{"time": "00:00:00", "value": 5}]}},
        })

        resp = await client.get(
            "/api/intraday/intradayStep/6YYJTG/2024-01-15",
            headers=auth_headers,
        )
        assert resp.status_code == 200
        assert resp.json()["data"] != {}

    async def test_invalid_collection(
        self, client: AsyncClient, auth_headers: dict
    ) -> None:
        resp = await client.get(
            "/api/intraday/invalidCollection/6YYJTG/2024-01-15",
            headers=auth_headers,
        )
        assert resp.status_code == 400


@pytest.mark.integration
class TestSummaryRoutes:
    async def test_get_summary_empty(
        self, client: AsyncClient, auth_headers: dict
    ) -> None:
        resp = await client.get(
            "/api/summary/6YYJTG/2024-01-15",
            headers=auth_headers,
        )
        assert resp.status_code == 200
        assert resp.json()["data"] == {}

    async def test_get_summary_range(
        self, client: AsyncClient, auth_headers: dict, mock_db: None
    ) -> None:
        db = get_test_database()
        await db["dailySummary"].insert_one({
            "user_id": "6YYJTG", "date": "2024-01-15",
            "data": {"summary": {"steps": 5000}},
        })
        await db["dailySummary"].insert_one({
            "user_id": "6YYJTG", "date": "2024-01-16",
            "data": {"summary": {"steps": 8000}},
        })

        resp = await client.get(
            "/api/summary/6YYJTG?start_date=2024-01-15&end_date=2024-01-16",
            headers=auth_headers,
        )
        assert resp.status_code == 200
        assert len(resp.json()) == 2


@pytest.mark.integration
class TestSleepRoutes:
    async def test_get_sleep_empty(
        self, client: AsyncClient, auth_headers: dict
    ) -> None:
        resp = await client.get(
            "/api/sleep/6YYJTG/2024-01-15",
            headers=auth_headers,
        )
        assert resp.status_code == 200
        assert resp.json()["data"] == {}


@pytest.mark.integration
class TestExportRoutes:
    async def test_export_summary_csv(
        self, client: AsyncClient, auth_headers: dict, mock_db: None
    ) -> None:
        db = get_test_database()
        await db["dailySummary"].insert_one({
            "user_id": "6YYJTG", "date": "2024-01-15",
            "data": {
                "summary": {
                    "steps": 5000,
                    "caloriesOut": 2000,
                    "distances": [{"activity": "total", "distance": 3.5}],
                    "heartRateZones": [
                        {"name": "Out of Range", "minutes": 100},
                        {"name": "Fat Burn", "minutes": 30},
                    ],
                }
            },
        })

        resp = await client.get(
            "/api/export/summary/6YYJTG?start_date=2024-01-15&end_date=2024-01-15",
            headers=auth_headers,
        )
        assert resp.status_code == 200
        assert "text/csv" in resp.headers["content-type"]
        assert "5000" in resp.text

    async def test_export_intraday_csv(
        self, client: AsyncClient, auth_headers: dict, mock_db: None
    ) -> None:
        db = get_test_database()
        await db["intradayStep"].insert_one({
            "user_id": "6YYJTG", "date": "2024-01-15",
            "data": {
                "activities-steps-intraday": {
                    "dataset": [
                        {"time": "00:00:00", "value": 5},
                        {"time": "00:01:00", "value": 10},
                    ],
                }
            },
        })

        resp = await client.get(
            "/api/export/intraday/intradayStep/6YYJTG?start_date=2024-01-15&end_date=2024-01-15",
            headers=auth_headers,
        )
        assert resp.status_code == 200
        assert "text/csv" in resp.headers["content-type"]
