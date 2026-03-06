from datetime import datetime

from fastapi import APIRouter, Depends, HTTPException, status

from app.dependencies import get_current_admin
from app.repositories import summary_repo, trial_repo, user_repo
from app.schemas.user import UserListItem

router = APIRouter(prefix="/admin", tags=["admin"])


@router.get("/users", response_model=list[UserListItem])
async def list_users(admin: dict = Depends(get_current_admin)) -> list[UserListItem]:
    """Admin view of all active trial users (replaces showAllUsers.html table)."""
    users = await user_repo.get_valid_users()
    result = []

    for u in users:
        fitbit_user_id = u.get("fitbit_info", {}).get("user_id", "") if u.get("fitbit_info") else ""
        device_info = u.get("device_info") or {}

        # Get latest daily summary
        summary_data: dict = {}
        if fitbit_user_id:
            today = datetime.now().strftime("%Y-%m-%d")
            doc = await summary_repo.find_one(fitbit_user_id, today)
            if doc:
                summary_data = doc.get("data", {}).get("summary", {})

        result.append(UserListItem(
            username=u["username"],
            device_id=u.get("device_id", ""),
            trial_start_time=u.get("trial_start_time"),
            last_sync_time=device_info.get("lastSyncTime"),
            battery_level=device_info.get("batteryLevel"),
            battery=device_info.get("battery", ""),
            steps=summary_data.get("steps"),
            distance=_get_total_distance(summary_data),
            resting_heart_rate=summary_data.get("restingHeartRate"),
            sedentary_minutes=summary_data.get("sedentaryMinutes"),
            lightly_active_minutes=summary_data.get("lightlyActiveMinutes"),
            fairly_active_minutes=summary_data.get("fairlyActiveMinutes"),
            very_active_minutes=summary_data.get("veryActiveMinutes"),
            daily_check=u.get("daily_check", False),
        ))
    return result


@router.post("/users/{username}/terminate")
async def terminate_user(
    username: str,
    admin: dict = Depends(get_current_admin),
) -> dict:
    result = await trial_repo.terminate_trial(username)
    if result is None:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="User not found")
    return {"message": f"Trial terminated for {username}."}


@router.post("/users/{username}/daily-check")
async def set_daily_check(
    username: str,
    enabled: bool = True,
    admin: dict = Depends(get_current_admin),
) -> dict:
    await user_repo.save_daily_check_flag(username, enabled)
    return {"message": f"Daily check {'enabled' if enabled else 'disabled'} for {username}."}


def _get_total_distance(summary: dict) -> float | None:
    distances = summary.get("distances", [])
    for d in distances:
        if d.get("activity") == "total":
            return d.get("distance")
    return None
