"""Device status monitoring service."""

from datetime import datetime, timedelta

import pytz
import structlog

from app.config import settings
from app.repositories import user_repo

logger = structlog.get_logger()


async def check_device_alerts(user: dict) -> dict[str, bool]:
    """Check device for battery and sync alerts. Returns alert flags."""
    alerts = {"low_battery": False, "no_sync": False}
    device_info = user.get("device_info")
    if not device_info:
        return alerts

    # Battery check
    battery_level = device_info.get("batteryLevel", 100)
    if battery_level < settings.battery_alert_threshold:
        alerts["low_battery"] = True
        logger.warning("low_battery", username=user["username"], battery=battery_level)

    # Sync check
    last_sync = device_info.get("lastSyncTime")
    if last_sync:
        tz = pytz.timezone(settings.timezone)
        now = datetime.now(tz)
        if isinstance(last_sync, str):
            last_sync = datetime.fromisoformat(last_sync)
        if hasattr(last_sync, "tzinfo") and last_sync.tzinfo is None:
            last_sync = tz.localize(last_sync)
        threshold = now - timedelta(hours=settings.sync_alert_hours)
        if last_sync < threshold:
            alerts["no_sync"] = True
            logger.warning("no_sync", username=user["username"], last_sync=str(last_sync))

    return alerts


async def get_all_device_statuses() -> list[dict]:
    """Get device status for all active users."""
    users = await user_repo.get_valid_users()
    statuses = []
    for user in users:
        device_info = user.get("device_info") or {}
        alerts = await check_device_alerts(user)
        statuses.append({
            "username": user["username"],
            "device_id": user.get("device_id", ""),
            "battery_level": device_info.get("batteryLevel"),
            "battery": device_info.get("battery", ""),
            "last_sync_time": device_info.get("lastSyncTime"),
            "device_version": device_info.get("deviceVersion", ""),
            **alerts,
        })
    return statuses
