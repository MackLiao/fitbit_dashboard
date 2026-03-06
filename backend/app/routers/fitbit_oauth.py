import base64

import httpx
from fastapi import APIRouter, Depends, HTTPException, status

from app.config import settings
from app.dependencies import get_current_user
from app.repositories import user_repo
from app.schemas.fitbit import FitbitAuthURL, FitbitCallbackResponse

router = APIRouter(prefix="/fitbit", tags=["fitbit"])


@router.get("/authorize", response_model=FitbitAuthURL)
async def get_auth_url(user: dict = Depends(get_current_user)) -> FitbitAuthURL:
    return FitbitAuthURL(auth_url=settings.fitbit_auth_url)


@router.get("/callback", response_model=FitbitCallbackResponse)
async def oauth_callback(
    code: str,
    user: dict = Depends(get_current_user),
) -> FitbitCallbackResponse:
    """Exchange authorization code for access/refresh tokens (mirrors views.py:163-228)."""
    # Exchange code for tokens
    credentials = base64.b64encode(
        f"{settings.fitbit_client_id}:{settings.fitbit_client_secret}".encode()
    ).decode()

    async with httpx.AsyncClient() as client:
        resp = await client.post(
            "https://api.fitbit.com/oauth2/token",
            headers={
                "Authorization": f"Basic {credentials}",
                "Content-Type": "application/x-www-form-urlencoded",
            },
            data={
                "clientId": settings.fitbit_client_id,
                "grant_type": "authorization_code",
                "redirect_uri": settings.fitbit_redirect_uri,
                "code": code,
            },
        )

    if resp.status_code != 200:
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail=f"Fitbit token exchange failed: {resp.text}",
        )

    token_data = resp.json()
    fitbit_user_id = token_data.get("user_id", "")

    # Check for duplicate Fitbit user_id (another user already bound)
    existing = await user_repo.find_by_fitbit_user_id(fitbit_user_id)
    if existing and existing["username"] != user["username"]:
        raise HTTPException(
            status_code=status.HTTP_409_CONFLICT,
            detail=f"Fitbit account {fitbit_user_id} is already linked to another user.",
        )

    fitbit_info = {
        "user_id": fitbit_user_id,
        "access_token": token_data.get("access_token", ""),
        "refresh_token": token_data.get("refresh_token", ""),
        "expires_in": token_data.get("expires_in", 3600),
        "token_type": token_data.get("token_type", "Bearer"),
        "scope": token_data.get("scope", ""),
    }

    await user_repo.save_fitbit_info(user["username"], fitbit_info)

    return FitbitCallbackResponse(
        success=True,
        message="Fitbit account linked successfully.",
        user_id=fitbit_user_id,
    )
