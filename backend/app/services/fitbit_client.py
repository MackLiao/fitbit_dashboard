"""Async Fitbit API client (replaces requestData.py + refreshToken.py)."""

import base64
from datetime import datetime

import httpx
import structlog

from app.config import settings
from app.repositories import request_history_repo, user_repo

logger = structlog.get_logger()

API_BASE = "https://api.fitbit.com"


class FitbitClient:
    def __init__(self, user_id: str, access_token: str, refresh_token: str):
        self.user_id = user_id
        self.access_token = access_token
        self.refresh_token_value = refresh_token

    def _headers(self) -> dict[str, str]:
        return {"Authorization": f"Bearer {self.access_token}"}

    async def refresh_token(self) -> bool:
        """Refresh the OAuth access token. Returns True on success."""
        credentials = base64.b64encode(
            f"{settings.fitbit_client_id}:{settings.fitbit_client_secret}".encode()
        ).decode()

        async with httpx.AsyncClient() as client:
            resp = await client.post(
                f"{API_BASE}/oauth2/token",
                headers={
                    "Authorization": f"Basic {credentials}",
                    "Content-Type": "application/x-www-form-urlencoded",
                },
                data={
                    "grant_type": "refresh_token",
                    "refresh_token": self.refresh_token_value,
                },
            )

        if resp.status_code != 200:
            logger.error("token_refresh_failed", user_id=self.user_id, status=resp.status_code)
            await request_history_repo.save(
                request_type="refreshToken",
                user_id=self.user_id,
                error=f"HTTP {resp.status_code}: {resp.text}",
            )
            return False

        data = resp.json()
        self.access_token = data["access_token"]
        self.refresh_token_value = data["refresh_token"]

        await user_repo.refresh_fitbit_token(
            self.user_id, self.access_token, self.refresh_token_value
        )
        logger.info("token_refreshed", user_id=self.user_id)
        return True

    async def get_daily_summary(self, date: str) -> dict | None:
        """Get daily activity summary for a date (YYYY-MM-DD)."""
        url = f"{API_BASE}/1/user/{self.user_id}/activities/date/{date}.json"
        return await self._get(url, f"summaryData-{date}")

    async def get_sleep(self, date: str) -> dict | None:
        """Get sleep data using API v1.2."""
        url = f"{API_BASE}/1.2/user/{self.user_id}/sleep/date/{date}.json"
        return await self._get(url, f"sleepData-{date}")

    async def get_intraday(
        self, resource: str, date: str, detail_level: str = "1min"
    ) -> dict | None:
        """Get intraday time series for a resource.

        resource: e.g. 'activities/steps', 'activities/heart'
        """
        url = (
            f"{API_BASE}/1/user/{self.user_id}/{resource}/date/{date}/1d/{detail_level}.json"
        )
        return await self._get(url, f"intradayData-{resource}-{date}")

    async def get_devices(self) -> list[dict] | None:
        """Get user's Fitbit devices."""
        url = f"{API_BASE}/1/user/{self.user_id}/devices.json"
        result = await self._get(url, "deviceData")
        return result if isinstance(result, list) else None

    async def _get(self, url: str, request_type: str) -> dict | list | None:
        """Make an authenticated GET request to Fitbit API."""
        try:
            async with httpx.AsyncClient() as client:
                resp = await client.get(url, headers=self._headers())

            if resp.status_code == 401:
                # Token expired, try refresh
                logger.info("token_expired_refreshing", user_id=self.user_id)
                if await self.refresh_token():
                    async with httpx.AsyncClient() as client:
                        resp = await client.get(url, headers=self._headers())
                else:
                    return None

            if resp.status_code != 200:
                logger.warning(
                    "fitbit_api_error",
                    user_id=self.user_id,
                    url=url,
                    status=resp.status_code,
                )
                await request_history_repo.save(
                    request_type=request_type,
                    user_id=self.user_id,
                    error=f"HTTP {resp.status_code}",
                )
                return None

            await request_history_repo.save(
                request_type=request_type,
                user_id=self.user_id,
            )
            return resp.json()

        except httpx.HTTPError as e:
            logger.error("fitbit_api_exception", user_id=self.user_id, error=str(e))
            await request_history_repo.save(
                request_type=request_type,
                user_id=self.user_id,
                error=str(e),
            )
            return None
