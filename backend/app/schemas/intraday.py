from pydantic import BaseModel


class IntradayQuery(BaseModel):
    user_id: str
    date: str  # "YYYY-MM-DD"
    collection: str  # e.g. "intradayStep"


class IntradayResponse(BaseModel):
    user_id: str
    date: str
    collection: str
    data: dict = {}
