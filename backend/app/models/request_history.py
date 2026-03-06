from datetime import datetime
from typing import Any

from pydantic import BaseModel, Field


class RequestHistoryDocument(BaseModel):
    """Represents a document in the `requestHistory` collection."""

    id: Any = Field(None, alias="_id")
    time: datetime
    type: str
    user_id: str
    error: str = ""
    new_sync: bool = Field(False, alias="newSync")
    last_sync_time_fitbit: datetime | None = Field(None, alias="lastSyncTime_fitbit")

    model_config = {"populate_by_name": True}
