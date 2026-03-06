from fastapi import APIRouter, Depends, HTTPException, status

from app.dependencies import get_current_user
from app.models.intraday import INTRADAY_COLLECTIONS
from app.repositories import intraday_repo
from app.schemas.intraday import IntradayResponse

router = APIRouter(prefix="/intraday", tags=["intraday"])


@router.get("/{collection}/{user_id}/{date}", response_model=IntradayResponse)
async def get_intraday(
    collection: str,
    user_id: str,
    date: str,
    user: dict = Depends(get_current_user),
) -> IntradayResponse:
    if collection not in INTRADAY_COLLECTIONS:
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail=f"Invalid collection. Must be one of: {INTRADAY_COLLECTIONS}",
        )

    doc = await intraday_repo.find_one(collection, user_id, date)
    return IntradayResponse(
        user_id=user_id,
        date=date,
        collection=collection,
        data=doc.get("data", {}) if doc else {},
    )


@router.get("/{collection}/{user_id}", response_model=list[IntradayResponse])
async def get_intraday_range(
    collection: str,
    user_id: str,
    start_date: str,
    end_date: str,
    user: dict = Depends(get_current_user),
) -> list[IntradayResponse]:
    if collection not in INTRADAY_COLLECTIONS:
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail=f"Invalid collection. Must be one of: {INTRADAY_COLLECTIONS}",
        )

    docs = await intraday_repo.find_range(collection, user_id, start_date, end_date)
    return [
        IntradayResponse(
            user_id=user_id,
            date=d["date"],
            collection=collection,
            data=d.get("data", {}),
        )
        for d in docs
    ]
