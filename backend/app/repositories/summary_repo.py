from app.database import get_database


async def save(user_id: str, date: str, data: dict) -> None:
    db = get_database()
    await db["dailySummary"].update_one(
        {"user_id": user_id, "date": date},
        {"$set": {"user_id": user_id, "date": date, "data": data}},
        upsert=True,
    )


async def find_one(user_id: str, date: str) -> dict | None:
    db = get_database()
    return await db["dailySummary"].find_one({"user_id": user_id, "date": date})


async def find_range(user_id: str, start_date: str, end_date: str) -> list[dict]:
    db = get_database()
    cursor = db["dailySummary"].find({
        "user_id": user_id,
        "date": {"$gte": start_date, "$lte": end_date},
    }).sort("date", 1)
    return await cursor.to_list(length=None)


async def find_latest(user_id: str) -> dict | None:
    db = get_database()
    cursor = db["dailySummary"].find({"user_id": user_id}).sort("date", -1).limit(1)
    docs = await cursor.to_list(length=1)
    return docs[0] if docs else None
