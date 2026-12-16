"""Seat check-in, check-out, reconfirmation, and two-hour expiry service."""

from datetime import datetime, timedelta, timezone

from fastapi import HTTPException, status
from sqlalchemy import select, update
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session, selectinload

from app.config import get_settings
from app.database import atomic_write_transaction
from app.models import Room, Seat, SeatSession, Student, utc_now
from app.schemas import ActiveSessionResponse, SeatSessionResponse
from app.services.qr import extract_qr_token


def _ensure_utc(dt: datetime) -> datetime:
    if dt.tzinfo is None:
        return dt.replace(tzinfo=timezone.utc)
    return dt.astimezone(timezone.utc)


def expire_stale_sessions(db: Session, now: datetime | None = None) -> int:
    """Expire all active sessions whose validity window has elapsed and release seats."""
    current_time = _ensure_utc(now or utc_now())

    with atomic_write_transaction(db):
        expired_sessions = db.scalars(
            select(SeatSession)
            .where(
                SeatSession.status == "active",
                SeatSession.expires_at <= current_time,
            )
            .options(selectinload(SeatSession.seat))
        ).all()

        if not expired_sessions:
            return 0

        for session in expired_sessions:
            session.status = "expired"
            if session.seat is not None and session.seat.status == "occupied":
                session.seat.status = "available"

        return len(expired_sessions)


def expire_if_any_stale(db: Session, now: datetime | None = None) -> int:
    """Quickly check for expired active sessions and release them only if needed."""
    current_time = _ensure_utc(now or utc_now())
    has_stale = db.scalar(
        select(SeatSession.id)
        .where(
            SeatSession.status == "active",
            SeatSession.expires_at <= current_time,
        )
        .limit(1)
    )
    if has_stale is None:
        return 0
    return expire_stale_sessions(db, now=current_time)


def _load_session_with_context(db: Session, session_id: int) -> SeatSession | None:
    return db.scalar(
        select(SeatSession)
        .where(SeatSession.id == session_id)
        .options(
            selectinload(SeatSession.seat).selectinload(Seat.table),
            selectinload(SeatSession.seat).selectinload(Seat.room).selectinload(Room.floor),
        )
    )


def _to_session_response(session: SeatSession, now: datetime) -> SeatSessionResponse:
    current_time = _ensure_utc(now)
    expires_at = _ensure_utc(session.expires_at)
    remaining = max(0, int((expires_at - current_time).total_seconds())) if session.status == "active" else 0
    seat = session.seat
    return SeatSessionResponse(
        id=session.id,
        seat_id=seat.id,
        seat_code=seat.seat_code,
        table_id=seat.table_id,
        table_code=seat.table.table_code,
        room_id=seat.room_id,
        room_code=seat.room.room_code,
        room_name=seat.room.name,
        floor_number=seat.room.floor.floor_number,
        floor_name=seat.room.floor.name,
        status=session.status,  # type: ignore[arg-type]
        checked_in_at=_ensure_utc(session.checked_in_at),
        last_confirmed_at=_ensure_utc(session.last_confirmed_at),
        expires_at=expires_at,
        checked_out_at=_ensure_utc(session.checked_out_at) if session.checked_out_at else None,
        remaining_seconds=remaining,
    )


def check_in_with_qr(
    db: Session,
    student: Student,
    raw_qr_input: str,
    now: datetime | None = None,
) -> SeatSessionResponse:
    """Validate a seat QR token and atomically create a two-hour active session."""
    current_time = _ensure_utc(now or utc_now())
    qr_token = extract_qr_token(raw_qr_input)
    if not qr_token:
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail="Invalid QR identifier.",
        )

    settings = get_settings()
    validity_window = timedelta(minutes=settings.seat_reconfirm_minutes)

    expire_if_any_stale(db, now=current_time)

    try:
        with atomic_write_transaction(db):
            seat = db.scalar(
                select(Seat)
                .where(Seat.qr_token == qr_token)
                .options(selectinload(Seat.room))
            )
            if seat is None:
                raise HTTPException(
                    status_code=status.HTTP_404_NOT_FOUND,
                    detail="Invalid QR code: no matching seat found.",
                )

            if not seat.room.is_active:
                raise HTTPException(
                    status_code=status.HTTP_409_CONFLICT,
                    detail=f"Room {seat.room.name} is currently closed.",
                )

            existing_student_session = db.scalar(
                select(SeatSession)
                .where(
                    SeatSession.student_id == student.id,
                    SeatSession.status == "active",
                )
                .options(selectinload(SeatSession.seat))
            )
            if existing_student_session is not None:
                if existing_student_session.seat_id == seat.id:
                    raise HTTPException(
                        status_code=status.HTTP_409_CONFLICT,
                        detail=(
                            f"You are already checked into seat {seat.seat_code}. "
                            "Use reconfirm to extend your session."
                        ),
                    )
                raise HTTPException(
                    status_code=status.HTTP_409_CONFLICT,
                    detail=(
                        f"You already hold an active session on seat "
                        f"{existing_student_session.seat.seat_code}. "
                        "Check out before claiming another seat."
                    ),
                )

            if seat.status != "available":
                raise HTTPException(
                    status_code=status.HTTP_409_CONFLICT,
                    detail=f"Seat {seat.seat_code} is currently {seat.status} and cannot be claimed.",
                )

            # Atomic conditional update guards against concurrent check-in races.
            update_result = db.execute(
                update(Seat)
                .where(Seat.id == seat.id, Seat.status == "available")
                .values(status="occupied", last_verified_at=current_time)
            )
            if update_result.rowcount != 1:
                raise HTTPException(
                    status_code=status.HTTP_409_CONFLICT,
                    detail=f"Seat {seat.seat_code} was just claimed by another student.",
                )

            session = SeatSession(
                seat_id=seat.id,
                student_id=student.id,
                status="active",
                checked_in_at=current_time,
                last_confirmed_at=current_time,
                expires_at=current_time + validity_window,
            )
            db.add(session)
            db.flush()
            session_id = session.id
    except IntegrityError as exc:
        raise HTTPException(
            status_code=status.HTTP_409_CONFLICT,
            detail="Seat or student already has an active session.",
        ) from exc

    created = _load_session_with_context(db, session_id)
    assert created is not None
    return _to_session_response(created, current_time)


def reconfirm_session(
    db: Session,
    student: Student,
    session_id: int | None = None,
    raw_qr_input: str | None = None,
    now: datetime | None = None,
) -> SeatSessionResponse:
    """Extend an active session's expiry by another two-hour validity period."""
    current_time = _ensure_utc(now or utc_now())
    settings = get_settings()
    validity_window = timedelta(minutes=settings.seat_reconfirm_minutes)

    expire_if_any_stale(db, now=current_time)

    with atomic_write_transaction(db):
        if session_id is not None:
            session = db.scalar(
                select(SeatSession)
                .where(SeatSession.id == session_id)
                .options(selectinload(SeatSession.seat))
            )
        else:
            session = db.scalar(
                select(SeatSession)
                .where(
                    SeatSession.student_id == student.id,
                    SeatSession.status == "active",
                )
                .options(selectinload(SeatSession.seat))
            )

        if session is None:
            raise HTTPException(
                status_code=status.HTTP_404_NOT_FOUND,
                detail="No matching seat session found.",
            )

        if session.student_id != student.id:
            raise HTTPException(
                status_code=status.HTTP_403_FORBIDDEN,
                detail="You cannot reconfirm another student's seat session.",
            )

        if session.status == "expired":
            raise HTTPException(
                status_code=status.HTTP_409_CONFLICT,
                detail="Session expired after the 2-hour reconfirmation window. Scan the QR code to check in again.",
            )

        if session.status != "active":
            raise HTTPException(
                status_code=status.HTTP_409_CONFLICT,
                detail="Cannot reconfirm a completed session.",
            )

        if raw_qr_input is not None:
            provided_token = extract_qr_token(raw_qr_input)
            if provided_token != session.seat.qr_token:
                raise HTTPException(
                    status_code=status.HTTP_400_BAD_REQUEST,
                    detail="Scanned QR code does not match your active seat.",
                )

        session.last_confirmed_at = current_time
        session.expires_at = current_time + validity_window
        session.seat.last_verified_at = current_time
        target_id = session.id

    refreshed = _load_session_with_context(db, target_id)
    assert refreshed is not None
    return _to_session_response(refreshed, current_time)


def check_out_session(
    db: Session,
    student: Student,
    session_id: int | None = None,
    now: datetime | None = None,
) -> SeatSessionResponse:
    """Complete an active session and release the occupied seat."""
    current_time = _ensure_utc(now or utc_now())

    expire_if_any_stale(db, now=current_time)

    with atomic_write_transaction(db):
        if session_id is not None:
            session = db.scalar(
                select(SeatSession)
                .where(SeatSession.id == session_id)
                .options(selectinload(SeatSession.seat))
            )
        else:
            session = db.scalar(
                select(SeatSession)
                .where(
                    SeatSession.student_id == student.id,
                    SeatSession.status == "active",
                )
                .options(selectinload(SeatSession.seat))
            )

        if session is None:
            raise HTTPException(
                status_code=status.HTTP_404_NOT_FOUND,
                detail="No matching seat session found.",
            )

        if session.student_id != student.id:
            raise HTTPException(
                status_code=status.HTTP_403_FORBIDDEN,
                detail="You cannot check out of another student's seat session.",
            )

        if session.status != "active":
            raise HTTPException(
                status_code=status.HTTP_409_CONFLICT,
                detail=f"Session is already {session.status} and cannot be checked out again.",
            )

        session.status = "completed"
        session.checked_out_at = current_time
        if session.seat is not None:
            session.seat.status = "available"
        target_id = session.id

    completed = _load_session_with_context(db, target_id)
    assert completed is not None
    return _to_session_response(completed, current_time)


def get_active_session_for_student(
    db: Session,
    student: Student,
    now: datetime | None = None,
) -> ActiveSessionResponse:
    """Return the authenticated student's currently active session, if any."""
    current_time = _ensure_utc(now or utc_now())
    expire_if_any_stale(db, now=current_time)

    active = db.scalar(
        select(SeatSession)
        .where(
            SeatSession.student_id == student.id,
            SeatSession.status == "active",
        )
        .options(
            selectinload(SeatSession.seat).selectinload(Seat.table),
            selectinload(SeatSession.seat).selectinload(Seat.room).selectinload(Room.floor),
        )
    )
    if active is None:
        return ActiveSessionResponse(has_active_session=False, session=None)

    return ActiveSessionResponse(
        has_active_session=True,
        session=_to_session_response(active, current_time),
    )


def get_session_detail(
    db: Session,
    student: Student,
    session_id: int,
    now: datetime | None = None,
) -> SeatSessionResponse:
    """Return details for a specific session owned by the authenticated student."""
    current_time = _ensure_utc(now or utc_now())
    expire_if_any_stale(db, now=current_time)

    session = _load_session_with_context(db, session_id)
    if session is None:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail=f"Session {session_id} not found.",
        )

    if session.student_id != student.id:
        raise HTTPException(
            status_code=status.HTTP_403_FORBIDDEN,
            detail="You cannot view another student's seat session.",
        )

    return _to_session_response(session, current_time)
