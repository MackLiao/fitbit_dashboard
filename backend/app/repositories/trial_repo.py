from datetime import datetime

from app.database import get_database


async def terminate_trial(username: str) -> dict | None:
    """Move user record to trialHistory and clear user's trial data."""
    db = get_database()
    user = await db["user"].find_one({"username": username})
    if user is None:
        return None

    history_doc = {
        "username": user["username"],
        "password": user["password"],
        "fitbit_info": user.get("fitbit_info"),
        "device_id": user.get("device_id", ""),
        "device_info": user.get("device_info"),
        "trial_start_time": user.get("trial_start_time"),
        "trial_end_time": datetime.now(),
    }
    await db["trialHistory"].insert_one(history_doc)

    # Clear trial data from user document
    await db["user"].update_one(
        {"username": username},
        {"$set": {
            "fitbit_info": None,
            "device_id": "",
            "device_info": None,
            "trial_start_time": None,
        }},
    )
    return history_doc


async def get_history(username: str) -> list[dict]:
    db = get_database()
    cursor = db["trialHistory"].find({"username": username}).sort("trial_end_time", -1)
    return await cursor.to_list(length=None)
