from fastapi import APIRouter, Depends, HTTPException, status

from app.dependencies import get_current_user
from app.repositories import trial_repo, user_repo
from app.schemas.device import DeviceSetupRequest
from app.schemas.user import UserProfile

router = APIRouter(prefix="/users", tags=["users"])


@router.get("/me", response_model=UserProfile)
async def get_profile(user: dict = Depends(get_current_user)) -> UserProfile:
    return UserProfile(
        username=user["username"],
        email=user.get("email", ""),
        admin=user.get("admin", False),
        device_id=user.get("device_id", ""),
        has_fitbit=user.get("fitbit_info") is not None,
        trial_start_time=user.get("trial_start_time"),
        device_info=user.get("device_info"),
    )


@router.post("/device", status_code=status.HTTP_200_OK)
async def set_device(
    body: DeviceSetupRequest,
    user: dict = Depends(get_current_user),
) -> dict:
    # Check uniqueness
    taken = await user_repo.is_device_id_taken(body.device_id, exclude_username=user["username"])
    if taken:
        raise HTTPException(
            status_code=status.HTTP_409_CONFLICT,
            detail=f"Device ID '{body.device_id}' is already in use.",
        )

    await user_repo.save_device_id(user["username"], body.device_id)
    return {"message": "Device ID set successfully.", "device_id": body.device_id}


@router.post("/terminate")
async def terminate_trial(user: dict = Depends(get_current_user)) -> dict:
    result = await trial_repo.terminate_trial(user["username"])
    if result is None:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="User not found")
    return {"message": "Trial terminated successfully."}


@router.get("/history")
async def get_trial_history(user: dict = Depends(get_current_user)) -> list[dict]:
    return await trial_repo.get_history(user["username"])
