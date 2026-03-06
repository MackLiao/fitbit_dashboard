"""Manual trigger for database backup."""

import asyncio

from app.database import close_db, connect_db
from app.services.backup_service import run_backup


async def main() -> None:
    await connect_db()
    try:
        await run_backup()
    finally:
        await close_db()


if __name__ == "__main__":
    asyncio.run(main())
