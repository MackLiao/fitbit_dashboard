from pydantic import BaseModel, Field


class DeviceSetupRequest(BaseModel):
    device_id: str = Field(..., min_length=1, max_length=100)
