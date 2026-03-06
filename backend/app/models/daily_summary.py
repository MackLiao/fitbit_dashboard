from typing import Any

from pydantic import BaseModel, Field


class DailySummaryDocument(BaseModel):
    """Represents a document in the `dailySummary` collection."""

    id: Any = Field(None, alias="_id")
    user_id: str
    date: str  # "YYYY-MM-DD"
    data: dict = {}

    model_config = {"populate_by_name": True}
