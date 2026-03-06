from datetime import datetime

from pydantic import BaseModel


class UserProfile(BaseModel):
    username: str
    email: str = ""
    admin: bool = False
    device_id: str = ""
    has_fitbit: bool = False
    trial_start_time: datetime | None = None
    device_info: dict | None = None


class UserListItem(BaseModel):
    username: str
    device_id: str = ""
    trial_start_time: datetime | None = None
    last_sync_time: datetime | None = None
    battery_level: int | None = None
    battery: str = ""
    steps: int | None = None
    distance: float | None = None
    resting_heart_rate: int | None = None
    sedentary_minutes: int | None = None
    lightly_active_minutes: int | None = None
    fairly_active_minutes: int | None = None
    very_active_minutes: int | None = None
    daily_check: bool = False
