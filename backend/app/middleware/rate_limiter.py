"""Simple in-memory rate limiter."""

import time
from collections import defaultdict

from fastapi import HTTPException, Request, status
from starlette.middleware.base import BaseHTTPMiddleware
from starlette.responses import Response

# Per-IP counters: {ip: [(timestamp, count)]}
_requests: dict[str, list[float]] = defaultdict(list)

# Limits per path prefix
RATE_LIMITS: dict[str, tuple[int, int]] = {
    "/api/auth/login": (100, 86400),     # 100 per day
    "/api/auth/register": (50, 86400),   # 50 per day
    "default": (1000, 60),               # 1000 per minute
}


class RateLimiterMiddleware(BaseHTTPMiddleware):
    async def dispatch(self, request: Request, call_next) -> Response:  # type: ignore[no-untyped-def]
        ip = request.client.host if request.client else "unknown"
        path = request.url.path

        # Find matching limit
        limit, window = RATE_LIMITS.get("default", (1000, 60))
        for prefix, (l, w) in RATE_LIMITS.items():
            if prefix != "default" and path.startswith(prefix):
                limit, window = l, w
                break

        key = f"{ip}:{path}"
        now = time.time()
        cutoff = now - window

        # Clean old entries and count
        _requests[key] = [t for t in _requests[key] if t > cutoff]

        if len(_requests[key]) >= limit:
            raise HTTPException(
                status_code=status.HTTP_429_TOO_MANY_REQUESTS,
                detail="Rate limit exceeded",
            )

        _requests[key].append(now)
        return await call_next(request)
