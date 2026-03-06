from pydantic import BaseModel


class FitbitAuthURL(BaseModel):
    auth_url: str


class FitbitCallbackResponse(BaseModel):
    success: bool
    message: str
    user_id: str = ""
