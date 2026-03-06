from pydantic import BaseModel


class DeviceSetupRequest(BaseModel):
    device_id: str
