from fastapi import APIRouter, Depends

from app.dependencies import get_current_user
from app.repositories import summary_repo
from app.schemas.summary import DailySummaryResponse

router = APIRouter(prefix="/summary", tags=["summary"])


@router.get("/{user_id}/{date}", response_model=DailySummaryResponse)
async def get_summary(
    user_id: str,
    date: str,
    user: dict = Depends(get_current_user),
) -> DailySummaryResponse:
    doc = await summary_repo.find_one(user_id, date)
    return DailySummaryResponse(
        user_id=user_id,
        date=date,
        data=doc.get("data", {}) if doc else {},
    )


@router.get("/{user_id}", response_model=list[DailySummaryResponse])
async def get_summary_range(
    user_id: str,
    start_date: str,
    end_date: str,
    user: dict = Depends(get_current_user),
) -> list[DailySummaryResponse]:
    docs = await summary_repo.find_range(user_id, start_date, end_date)
    return [
        DailySummaryResponse(
            user_id=user_id,
            date=d["date"],
            data=d.get("data", {}),
        )
        for d in docs
    ]
