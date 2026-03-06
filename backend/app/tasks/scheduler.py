"""APScheduler setup (replaces systemd timers)."""

import structlog
from apscheduler.schedulers.asyncio import AsyncIOScheduler
from apscheduler.triggers.cron import CronTrigger
from apscheduler.triggers.interval import IntervalTrigger

from app.services.backup_service import run_backup
from app.services.data_pull_service import pull_all_users

logger = structlog.get_logger()

_scheduler: AsyncIOScheduler | None = None


def start_scheduler() -> AsyncIOScheduler:
    global _scheduler
    _scheduler = AsyncIOScheduler()

    # Pull data every 15 minutes (replaces systemd timer)
    _scheduler.add_job(
        pull_all_users,
        trigger=IntervalTrigger(minutes=15),
        id="pull_data",
        name="Pull Fitbit data for all users",
        max_instances=1,
        replace_existing=True,
    )

    # Daily backup at 00:05 (replaces systemd timer)
    _scheduler.add_job(
        run_backup,
        trigger=CronTrigger(hour=0, minute=5),
        id="daily_backup",
        name="Daily database backup",
        max_instances=1,
        replace_existing=True,
    )

    _scheduler.start()
    logger.info("scheduler_started", jobs=["pull_data (15min)", "daily_backup (00:05)"])
    return _scheduler


def stop_scheduler() -> None:
    global _scheduler
    if _scheduler:
        _scheduler.shutdown(wait=False)
        _scheduler = None
        logger.info("scheduler_stopped")
