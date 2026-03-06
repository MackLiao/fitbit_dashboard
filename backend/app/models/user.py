from datetime import datetime
from typing import Any

from pydantic import BaseModel, Field


class FitbitInfo(BaseModel):
    user_id: str
    access_token: str
    refresh_token: str
    expires_in: int = 3600
    token_type: str = "Bearer"
    scope: str = ""


class DeviceInfo(BaseModel):
    id: str = ""
    type: str = ""
    device_version: str = Field("", alias="deviceVersion")
    battery: str = ""
    battery_level: int = Field(0, alias="batteryLevel")
    last_sync_time: datetime | None = Field(None, alias="lastSyncTime")
    mac: str = ""
    features: list[str] = []

    model_config = {"populate_by_name": True}


class UserDocument(BaseModel):
    """Represents a document in the `user` MongoDB collection."""

    id: Any = Field(None, alias="_id")
    username: str
    password: str
    email: str = ""
    admin: bool = False
    fitbit_info: FitbitInfo | None = None
    device_id: str = ""
    device_info: DeviceInfo | None = None
    trial_start_time: datetime | None = None
    sync_alert_time: datetime | None = None
    battery_alert_time: datetime | None = None
    daily_check: bool = False

    model_config = {"populate_by_name": True}


class TrialHistoryDocument(BaseModel):
    """Represents a document in the `trialHistory` collection."""

    id: Any = Field(None, alias="_id")
    username: str
    password: str
    fitbit_info: dict | None = None
    device_id: str = ""
    device_info: dict | None = None
    trial_start_time: datetime | None = None
    trial_end_time: datetime | None = None

    model_config = {"populate_by_name": True}
