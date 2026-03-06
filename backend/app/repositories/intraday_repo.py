"""Generic repository for all 6 intraday collections."""

from app.database import get_database
from app.models.intraday import INTRADAY_COLLECTIONS


def _validate_collection(collection: str) -> None:
    if collection not in INTRADAY_COLLECTIONS:
        raise ValueError(f"Invalid intraday collection: {collection}")


async def save(collection: str, user_id: str, date: str, data: dict) -> None:
    _validate_collection(collection)
    db = get_database()
    await db[collection].update_one(
        {"user_id": user_id, "date": date},
        {"$set": {"user_id": user_id, "date": date, "data": data}},
        upsert=True,
    )


async def find_one(collection: str, user_id: str, date: str) -> dict | None:
    _validate_collection(collection)
    db = get_database()
    return await db[collection].find_one({"user_id": user_id, "date": date})


async def find_range(
    collection: str, user_id: str, start_date: str, end_date: str
) -> list[dict]:
    _validate_collection(collection)
    db = get_database()
    cursor = db[collection].find({
        "user_id": user_id,
        "date": {"$gte": start_date, "$lte": end_date},
    }).sort("date", 1)
    return await cursor.to_list(length=None)
