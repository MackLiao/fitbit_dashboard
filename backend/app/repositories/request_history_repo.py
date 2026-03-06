from datetime import datetime

from app.database import get_database


async def save(
    request_type: str,
    user_id: str,
    error: str = "",
    new_sync: bool = False,
    last_sync_time: datetime | None = None,
) -> None:
    db = get_database()
    doc: dict = {
        "time": datetime.now(),
        "type": request_type,
        "user_id": user_id,
        "error": error,
        "newSync": new_sync,
    }
    if last_sync_time:
        doc["lastSyncTime_fitbit"] = last_sync_time
    await db["requestHistory"].insert_one(doc)


async def get_sync_frequency(user_id: str, date: str | None = None) -> list[dict]:
    """Get request history entries with new syncs for frequency analysis."""
    db = get_database()
    query: dict = {"user_id": user_id, "newSync": True}
    if date:
        query["time"] = {"$gte": datetime.fromisoformat(date)}
    cursor = db["requestHistory"].find(query).sort("time", -1)
    return await cursor.to_list(length=None)
