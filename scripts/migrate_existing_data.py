"""One-time migration to normalize existing MongoDB documents.

Ensures all documents have the expected fields with proper defaults.
Safe to run multiple times (idempotent).
"""

import asyncio

from app.database import close_db, connect_db, get_database


async def main() -> None:
    await connect_db()
    db = get_database()

    # Normalize user documents
    print("Normalizing user documents...")
    cursor = db["user"].find({})
    count = 0
    async for doc in cursor:
        updates: dict = {}
        if "email" not in doc:
            updates["email"] = ""
        if "admin" not in doc:
            updates["admin"] = False
        if "daily_check" not in doc:
            updates["daily_check"] = False
        if "device_id" not in doc:
            updates["device_id"] = ""
        if "device_info" not in doc:
            updates["device_info"] = None
        if "trial_start_time" not in doc:
            updates["trial_start_time"] = None

        if updates:
            await db["user"].update_one({"_id": doc["_id"]}, {"$set": updates})
            count += 1

    print(f"  Updated {count} user documents.")

    # Verify collection indexes
    print("Creating indexes...")
    await db["user"].create_index("username", unique=True)
    await db["user"].create_index("fitbit_info.user_id")
    await db["dailySummary"].create_index([("user_id", 1), ("date", 1)], unique=True)
    await db["sleep"].create_index([("user_id", 1), ("date", 1)], unique=True)

    intraday_collections = [
        "intradayStep", "intradayHeart", "intradayCalories",
        "intradayDistance", "intradayFloors", "intradayElevation",
    ]
    for coll in intraday_collections:
        await db[coll].create_index([("user_id", 1), ("date", 1)], unique=True)

    await db["requestHistory"].create_index([("user_id", 1), ("time", -1)])
    await db["trialHistory"].create_index("username")

    print("Migration complete.")
    await close_db()


if __name__ == "__main__":
    asyncio.run(main())
