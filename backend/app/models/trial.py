from datetime import datetime
from typing import Any

from pydantic import BaseModel, Field


class TrialHistoryDocument(BaseModel):
    """Represents a completed trial in the `trialHistory` collection."""

    id: Any = Field(None, alias="_id")
    username: str
    password: str
    fitbit_info: dict | None = None
    device_id: str = ""
    device_info: dict | None = None
    trial_start_time: datetime | None = None
    trial_end_time: datetime | None = None

    model_config = {"populate_by_name": True}
