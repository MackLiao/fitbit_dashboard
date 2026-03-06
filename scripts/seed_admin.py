"""Create an admin user in the database."""

import asyncio
import sys

from app.database import close_db, connect_db, get_database
from app.security import hash_password


async def main() -> None:
    username = sys.argv[1] if len(sys.argv) > 1 else "admin"
    password = sys.argv[2] if len(sys.argv) > 2 else "admin123"
    email = sys.argv[3] if len(sys.argv) > 3 else "admin@wustl.edu"

    await connect_db()
    db = get_database()

    existing = await db["user"].find_one({"username": username})
    if existing:
        print(f"User '{username}' already exists. Updating to admin...")
        await db["user"].update_one(
            {"username": username},
            {"$set": {"admin": True}},
        )
    else:
        await db["user"].insert_one({
            "username": username,
            "password": hash_password(password),
            "email": email,
            "admin": True,
            "fitbit_info": None,
            "device_id": "",
            "device_info": None,
            "trial_start_time": None,
            "daily_check": False,
        })
        print(f"Admin user '{username}' created.")

    await close_db()


if __name__ == "__main__":
    asyncio.run(main())
