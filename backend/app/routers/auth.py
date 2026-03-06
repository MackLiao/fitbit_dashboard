from fastapi import APIRouter, Depends, HTTPException, status

from app.database import get_database
from app.dependencies import get_current_user
from app.schemas.auth import LoginRequest, RefreshRequest, RegisterRequest, TokenResponse
from app.schemas.user import UserProfile
from app.security import (
    JWTError,
    create_access_token,
    create_refresh_token,
    decode_token,
    hash_password,
    verify_password,
)

router = APIRouter(prefix="/auth", tags=["auth"])


@router.post("/register", response_model=TokenResponse, status_code=status.HTTP_201_CREATED)
async def register(body: RegisterRequest) -> TokenResponse:
    db = get_database()
    existing = await db["user"].find_one({"username": body.username})
    if existing:
        raise HTTPException(status_code=status.HTTP_409_CONFLICT, detail="Username already exists")

    pw_hash = hash_password(body.password)
    user_doc = {
        "username": body.username,
        "password": pw_hash,
        "email": body.email,
        "admin": False,
        "fitbit_info": None,
        "device_id": "",
        "device_info": None,
        "trial_start_time": None,
        "daily_check": False,
    }
    await db["user"].insert_one(user_doc)

    access = create_access_token(body.username, extra={"admin": False})
    refresh = create_refresh_token(body.username)
    return TokenResponse(access_token=access, refresh_token=refresh)


@router.post("/login", response_model=TokenResponse)
async def login(body: LoginRequest) -> TokenResponse:
    db = get_database()
    user = await db["user"].find_one({"username": body.username})
    if user is None:
        raise HTTPException(status_code=status.HTTP_401_UNAUTHORIZED, detail="Invalid credentials")

    if not verify_password(body.password, user["password"]):
        raise HTTPException(status_code=status.HTTP_401_UNAUTHORIZED, detail="Invalid credentials")

    access = create_access_token(body.username, extra={"admin": user.get("admin", False)})
    refresh = create_refresh_token(body.username)
    return TokenResponse(access_token=access, refresh_token=refresh)


@router.post("/refresh", response_model=TokenResponse)
async def refresh_token(body: RefreshRequest) -> TokenResponse:
    try:
        payload = decode_token(body.refresh_token)
        if payload.get("type") != "refresh":
            raise HTTPException(
                status_code=status.HTTP_401_UNAUTHORIZED, detail="Invalid token type"
            )
        username: str | None = payload.get("sub")
        if username is None:
            raise HTTPException(
                status_code=status.HTTP_401_UNAUTHORIZED, detail="Invalid token payload"
            )
    except JWTError:
        raise HTTPException(
            status_code=status.HTTP_401_UNAUTHORIZED, detail="Invalid or expired refresh token"
        )

    db = get_database()
    user = await db["user"].find_one({"username": username})
    if user is None:
        raise HTTPException(status_code=status.HTTP_401_UNAUTHORIZED, detail="User not found")

    access = create_access_token(username, extra={"admin": user.get("admin", False)})
    refresh = create_refresh_token(username)
    return TokenResponse(access_token=access, refresh_token=refresh)


@router.get("/me", response_model=UserProfile)
async def get_me(user: dict = Depends(get_current_user)) -> UserProfile:
    return UserProfile(
        username=user["username"],
        email=user.get("email", ""),
        admin=user.get("admin", False),
        device_id=user.get("device_id", ""),
        has_fitbit=user.get("fitbit_info") is not None,
        trial_start_time=user.get("trial_start_time"),
        device_info=user.get("device_info"),
    )
