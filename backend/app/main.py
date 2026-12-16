"""FastAPI application entrypoint for SeatSense."""

import asyncio
from collections.abc import AsyncIterator
from contextlib import asynccontextmanager, suppress

from fastapi import FastAPI
from fastapi.middleware.cors import CORSMiddleware
from sqlalchemy import Engine
from sqlalchemy.orm import sessionmaker

from app.config import get_settings
from app.database import SessionLocal, engine, init_db
from app.routers import auth, floors, layout, qr, rooms, seats, sessions, tables
from app.seed import seed_layout
from app.services.sessions import expire_stale_sessions


async def _expiry_reaper_loop(
    interval_seconds: int,
    session_factory: sessionmaker,
) -> None:
    """Periodically release expired two-hour seat sessions in the background."""
    sleep_seconds = max(1, interval_seconds)
    while True:
        await asyncio.sleep(sleep_seconds)
        db = session_factory()
        try:
            expire_stale_sessions(db)
        finally:
            db.close()


def create_app(
    db_engine: Engine | None = None,
    session_factory: sessionmaker | None = None,
    start_reaper: bool = True,
) -> FastAPI:
    """Construct and configure the FastAPI application."""
    settings = get_settings()
    target_engine = db_engine or engine
    target_session_factory = session_factory or SessionLocal

    @asynccontextmanager
    async def lifespan(_app: FastAPI) -> AsyncIterator[None]:
        """Initialize schema, seed idempotent sample data, and run expiry reaper."""
        init_db(target_engine)
        db = target_session_factory()
        try:
            if settings.seed_sample_data:
                seed_layout(db)
            expire_stale_sessions(db)
        finally:
            db.close()

        reaper_task: asyncio.Task[None] | None = None
        if start_reaper:
            reaper_task = asyncio.create_task(
                _expiry_reaper_loop(
                    settings.expiry_check_interval_seconds,
                    target_session_factory,
                )
            )
        try:
            yield
        finally:
            if reaper_task is not None:
                reaper_task.cancel()
                with suppress(asyncio.CancelledError):
                    await reaper_task

    application = FastAPI(
        title="SeatSense API",
        description=(
            "Intelligent LRC Seat Availability System backend. "
            "Occupancy is determined by QR check-in and two-hour periodic reconfirmation."
        ),
        version="0.3.0",
        lifespan=lifespan,
    )

    application.add_middleware(
        CORSMiddleware,
        allow_origins=settings.cors_origins,
        allow_credentials=True,
        allow_methods=["*"],
        allow_headers=["*"],
    )

    @application.get("/health", tags=["Health"])
    def health_check() -> dict[str, str]:
        """Return service health status."""
        return {"status": "ok", "service": "seatsense-backend"}

    application.include_router(auth.router)
    application.include_router(layout.router)
    application.include_router(floors.router)
    application.include_router(rooms.router)
    application.include_router(tables.router)
    application.include_router(seats.router)
    application.include_router(qr.router)
    application.include_router(sessions.router)
    return application


app = create_app()
