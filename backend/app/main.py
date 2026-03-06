from collections.abc import AsyncIterator
from contextlib import asynccontextmanager

import structlog
from fastapi import FastAPI
from fastapi.middleware.cors import CORSMiddleware

from app.database import close_db, connect_db
from app.middleware.logging import LoggingMiddleware
from app.routers import admin, auth, export, fitbit_oauth, intraday, sleep, summary, users, websocket
from app.tasks.scheduler import start_scheduler, stop_scheduler

structlog.configure(
    processors=[
        structlog.processors.TimeStamper(fmt="iso"),
        structlog.processors.add_log_level,
        structlog.dev.ConsoleRenderer(),
    ],
)


@asynccontextmanager
async def lifespan(app: FastAPI) -> AsyncIterator[None]:
    await connect_db()
    start_scheduler()
    yield
    stop_scheduler()
    await close_db()


app = FastAPI(
    title="Fitbit Research Dashboard",
    version="2.0.0",
    lifespan=lifespan,
)

app.add_middleware(LoggingMiddleware)
app.add_middleware(
    CORSMiddleware,
    allow_origins=["http://localhost:5173", "http://localhost:3000"],
    allow_credentials=True,
    allow_methods=["*"],
    allow_headers=["*"],
)

app.include_router(auth.router, prefix="/api")
app.include_router(users.router, prefix="/api")
app.include_router(admin.router, prefix="/api")
app.include_router(fitbit_oauth.router, prefix="/api")
app.include_router(intraday.router, prefix="/api")
app.include_router(summary.router, prefix="/api")
app.include_router(sleep.router, prefix="/api")
app.include_router(export.router, prefix="/api")
app.include_router(websocket.router, prefix="/api")
