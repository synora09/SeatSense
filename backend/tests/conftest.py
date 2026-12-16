"""Shared pytest fixtures for SeatSense backend tests."""

from collections.abc import Generator
from datetime import datetime, timedelta, timezone
from pathlib import Path

from fastapi.testclient import TestClient
import pytest
from sqlalchemy import Engine
from sqlalchemy.orm import Session, sessionmaker

from app.database import create_db_engine, get_db, init_db
from app.main import create_app
from app.seed import seed_layout
from app.services.clock import get_clock


class ControllableClock:
    """Controllable UTC clock for deterministic expiry and reconfirmation tests."""

    def __init__(self, initial: datetime | None = None) -> None:
        self.current = initial or datetime(2026, 12, 17, 10, 0, 0, tzinfo=timezone.utc)

    def __call__(self) -> datetime:
        return self.current

    def advance(self, *, hours: int = 0, minutes: int = 0, seconds: int = 0) -> datetime:
        self.current = self.current + timedelta(hours=hours, minutes=minutes, seconds=seconds)
        return self.current


@pytest.fixture()
def test_clock() -> ControllableClock:
    """Provide a controllable clock starting at a fixed UTC timestamp."""
    return ControllableClock()


@pytest.fixture()
def test_db_engine(tmp_path: Path) -> Generator[Engine, None, None]:
    """Create an isolated file-backed SQLite engine for each test."""
    db_file = tmp_path / "test_seatsense.db"
    db_engine = create_db_engine(f"sqlite:///{db_file.as_posix()}")
    init_db(db_engine)
    yield db_engine
    db_engine.dispose()


@pytest.fixture()
def db_session_factory(test_db_engine: Engine) -> sessionmaker:
    """Provide a sessionmaker bound to the isolated test engine."""
    return sessionmaker(
        bind=test_db_engine,
        autoflush=False,
        autocommit=False,
        expire_on_commit=False,
    )


@pytest.fixture()
def db_session(db_session_factory: sessionmaker) -> Generator[Session, None, None]:
    """Provide a seeded SQLAlchemy session bound to the isolated test engine."""
    session = db_session_factory()
    seed_layout(session)
    try:
        yield session
    finally:
        session.close()


@pytest.fixture()
def client(
    test_db_engine: Engine,
    db_session_factory: sessionmaker,
    test_clock: ControllableClock,
) -> Generator[TestClient, None, None]:
    """Provide a FastAPI TestClient wired to the isolated test DB and test clock."""
    seed_session = db_session_factory()
    seed_layout(seed_session)
    seed_session.close()

    app = create_app(
        db_engine=test_db_engine,
        session_factory=db_session_factory,
        start_reaper=False,
    )

    def override_get_db() -> Generator[Session, None, None]:
        session = db_session_factory()
        try:
            yield session
        finally:
            session.close()

    app.dependency_overrides[get_db] = override_get_db
    app.dependency_overrides[get_clock] = lambda: test_clock

    with TestClient(app) as test_client:
        yield test_client
