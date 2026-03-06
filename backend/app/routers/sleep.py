from fastapi import APIRouter, Depends

from app.dependencies import get_current_user
from app.repositories import sleep_repo
from app.schemas.sleep import SleepResponse

router = APIRouter(prefix="/sleep", tags=["sleep"])


@router.get("/{user_id}/{date}", response_model=SleepResponse)
async def get_sleep(
    user_id: str,
    date: str,
    user: dict = Depends(get_current_user),
) -> SleepResponse:
    doc = await sleep_repo.find_one(user_id, date)
    return SleepResponse(
        user_id=user_id,
        date=date,
        data=doc.get("data", {}) if doc else {},
    )


@router.get("/{user_id}", response_model=list[SleepResponse])
async def get_sleep_range(
    user_id: str,
    start_date: str,
    end_date: str,
    user: dict = Depends(get_current_user),
) -> list[SleepResponse]:
    docs = await sleep_repo.find_range(user_id, start_date, end_date)
    return [
        SleepResponse(
            user_id=user_id,
            date=d["date"],
            data=d.get("data", {}),
        )
        for d in docs
    ]
