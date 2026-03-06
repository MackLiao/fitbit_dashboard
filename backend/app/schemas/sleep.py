from pydantic import BaseModel


class SleepResponse(BaseModel):
    user_id: str
    date: str
    data: dict = {}
