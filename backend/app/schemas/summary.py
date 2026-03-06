from pydantic import BaseModel


class DailySummaryResponse(BaseModel):
    user_id: str
    date: str
    data: dict = {}
