"""Manual trigger for data pull (can also be used as CLI entry point)."""

import asyncio

from app.database import close_db, connect_db
from app.services.data_pull_service import pull_all_users


async def main() -> None:
    await connect_db()
    try:
        await pull_all_users()
    finally:
        await close_db()


if __name__ == "__main__":
    asyncio.run(main())
