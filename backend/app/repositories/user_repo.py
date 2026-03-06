from datetime import datetime

from motor.motor_asyncio import AsyncIOMotorDatabase

from app.database import get_database


def _db() -> AsyncIOMotorDatabase:  # type: ignore[type-arg]
    return get_database()


async def create_user(username: str, pw_hash: str, email: str = "") -> dict:
    doc = {
        "username": username,
        "password": pw_hash,
        "email": email,
        "admin": False,
        "fitbit_info": None,
        "device_id": "",
        "device_info": None,
        "trial_start_time": None,
        "daily_check": False,
    }
    result = await _db()["user"].insert_one(doc)
    doc["_id"] = result.inserted_id
    return doc


async def find_by_username(username: str) -> dict | None:
    return await _db()["user"].find_one({"username": username})


async def find_by_fitbit_user_id(fitbit_user_id: str) -> dict | None:
    return await _db()["user"].find_one({"fitbit_info.user_id": fitbit_user_id})


async def get_valid_users() -> list[dict]:
    """Users that have both device_id and fitbit_info (active trials)."""
    cursor = _db()["user"].find({
        "device_id": {"$ne": ""},
        "fitbit_info": {"$ne": None},
    })
    return await cursor.to_list(length=None)


async def get_all_users() -> list[dict]:
    cursor = _db()["user"].find({})
    return await cursor.to_list(length=None)


async def save_fitbit_info(username: str, fitbit_info: dict) -> None:
    await _db()["user"].update_one(
        {"username": username},
        {"$set": {"fitbit_info": fitbit_info}},
    )


async def delete_fitbit_info(username: str) -> None:
    await _db()["user"].update_one(
        {"username": username},
        {"$set": {"fitbit_info": None}},
    )


async def refresh_fitbit_token(
    fitbit_user_id: str, new_access: str, new_refresh: str
) -> None:
    await _db()["user"].update_one(
        {"fitbit_info.user_id": fitbit_user_id},
        {"$set": {
            "fitbit_info.access_token": new_access,
            "fitbit_info.refresh_token": new_refresh,
        }},
    )


async def save_device_id(username: str, device_id: str) -> None:
    await _db()["user"].update_one(
        {"username": username},
        {"$set": {
            "device_id": device_id,
            "trial_start_time": datetime.now(),
        }},
    )


async def update_device_info(fitbit_user_id: str, device_info: dict) -> None:
    await _db()["user"].update_one(
        {"fitbit_info.user_id": fitbit_user_id},
        {"$set": {"device_info": device_info}},
    )


async def save_sync_alert_time(username: str) -> None:
    await _db()["user"].update_one(
        {"username": username},
        {"$set": {"sync_alert_time": datetime.now()}},
    )


async def save_battery_alert_time(username: str) -> None:
    await _db()["user"].update_one(
        {"username": username},
        {"$set": {"battery_alert_time": datetime.now()}},
    )


async def save_daily_check_flag(username: str, flag: bool) -> None:
    await _db()["user"].update_one(
        {"username": username},
        {"$set": {"daily_check": flag}},
    )


async def get_admin_emails() -> list[str]:
    cursor = _db()["user"].find({"admin": True, "email": {"$ne": ""}})
    admins = await cursor.to_list(length=None)
    return [a["email"] for a in admins]


async def is_device_id_taken(device_id: str, exclude_username: str = "") -> bool:
    query: dict = {"device_id": device_id}
    if exclude_username:
        query["username"] = {"$ne": exclude_username}
    return await _db()["user"].find_one(query) is not None
