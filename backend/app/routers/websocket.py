"""WebSocket endpoint for real-time device status updates."""

import asyncio
import json

from fastapi import APIRouter, WebSocket, WebSocketDisconnect
from starlette.websockets import WebSocketState

from app.services.device_service import get_all_device_statuses

router = APIRouter(tags=["websocket"])

_connected: set[WebSocket] = set()


@router.websocket("/ws/devices")
async def device_status_ws(websocket: WebSocket) -> None:
    await websocket.accept()
    _connected.add(websocket)
    try:
        while True:
            statuses = await get_all_device_statuses()
            # Convert datetime objects to strings for JSON serialization
            for s in statuses:
                if s.get("last_sync_time"):
                    s["last_sync_time"] = str(s["last_sync_time"])
            await websocket.send_json(statuses)
            await asyncio.sleep(30)
    except WebSocketDisconnect:
        pass
    finally:
        _connected.discard(websocket)
