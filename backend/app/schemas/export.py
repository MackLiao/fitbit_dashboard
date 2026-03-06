from pydantic import BaseModel, Field


class ExportRequest(BaseModel):
    user_id: str
    start_date: str = Field(..., pattern=r"^\d{4}-\d{2}-\d{2}$")
    end_date: str = Field(..., pattern=r"^\d{4}-\d{2}-\d{2}$")
    data_type: str = "intraday"  # "intraday", "summary", "sleep"
