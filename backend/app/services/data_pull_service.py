"""Data pull service (replaces run_pull_user_data.py).

Pulls Fitbit data for all valid users: device info, daily summary,
sleep, and all 6 intraday metrics.
"""

from datetime import datetime

import pytz
import structlog

from app.config import settings
from app.repositories import intraday_repo, sleep_repo, summary_repo, user_repo
from app.services.fitbit_client import FitbitClient

logger = structlog.get_logger()

# Resource -> collection name mapping
INTRADAY_RESOURCES = {
    "activities/steps": "intradayStep",
    "activities/heart": "intradayHeart",
    "activities/calories": "intradayCalories",
    "activities/distance": "intradayDistance",
    "activities/floors": "intradayFloors",
    "activities/elevation": "intradayElevation",
}


async def pull_all_users() -> None:
    """Pull data for all active users. Called every 15 minutes."""
    tz = pytz.timezone(settings.timezone)
    today = datetime.now(tz).strftime("%Y-%m-%d")

    users = await user_repo.get_valid_users()
    logger.info("data_pull_start", user_count=len(users), date=today)

    for user in users:
        fitbit_info = user.get("fitbit_info", {})
        if not fitbit_info:
            continue

        user_id = fitbit_info["user_id"]
        username = user["username"]

        client = FitbitClient(
            user_id=user_id,
            access_token=fitbit_info["access_token"],
            refresh_token=fitbit_info["refresh_token"],
        )

        try:
            # 1. Refresh token
            await client.refresh_token()

            # 2. Device info
            await _pull_device_info(client, user_id)

            # 3. Daily summary
            await _pull_daily_summary(client, user_id, today)

            # 4. Sleep data
            await _pull_sleep(client, user_id, today)

            # 5. All intraday metrics
            for resource, collection in INTRADAY_RESOURCES.items():
                await _pull_intraday(client, user_id, today, resource, collection)

            logger.info("data_pull_user_done", username=username, user_id=user_id)

        except Exception:
            logger.exception("data_pull_user_error", username=username, user_id=user_id)

    logger.info("data_pull_complete", user_count=len(users))


async def _pull_device_info(client: FitbitClient, user_id: str) -> None:
    devices = await client.get_devices()
    if devices and len(devices) > 0:
        # Use the first device (primary tracker)
        device_data = devices[0]
        await user_repo.update_device_info(user_id, device_data)

        # Check battery level
        battery_level = device_data.get("batteryLevel", 100)
        if battery_level < settings.battery_alert_threshold:
            logger.warning("low_battery", user_id=user_id, battery=battery_level)


async def _pull_daily_summary(client: FitbitClient, user_id: str, date: str) -> None:
    data = await client.get_daily_summary(date)
    if data:
        await summary_repo.save(user_id, date, data)


async def _pull_sleep(client: FitbitClient, user_id: str, date: str) -> None:
    data = await client.get_sleep(date)
    if data:
        await sleep_repo.save(user_id, date, data)


async def _pull_intraday(
    client: FitbitClient,
    user_id: str,
    date: str,
    resource: str,
    collection: str,
) -> None:
    data = await client.get_intraday(resource, date)
    if data:
        await intraday_repo.save(collection, user_id, date, data)
