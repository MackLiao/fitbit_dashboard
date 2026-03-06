from typing import Any

from pydantic import BaseModel, Field

# All 6 intraday collection names
INTRADAY_COLLECTIONS = [
    "intradayStep",
    "intradayHeart",
    "intradayCalories",
    "intradayDistance",
    "intradayFloors",
    "intradayElevation",
]


class IntradayDocument(BaseModel):
    """Generic document for any intraday collection."""

    id: Any = Field(None, alias="_id")
    user_id: str
    date: str  # "YYYY-MM-DD"
    data: dict = {}

    model_config = {"populate_by_name": True}
