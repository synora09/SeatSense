"""Seat check-in, check-out, reconfirmation, and active session endpoints."""

from fastapi import APIRouter, Depends, status
from sqlalchemy.orm import Session

from app.database import get_db
from app.models import Student
from app.schemas import (
    ActiveSessionResponse,
    SeatSessionResponse,
    SessionCheckInRequest,
    SessionReconfirmRequest,
)
from app.services import sessions as session_service
from app.services.auth import get_current_student
from app.services.clock import ClockFn, get_clock

router = APIRouter(prefix="/api/sessions", tags=["Sessions"])


@router.post(
    "/check-in",
    response_model=SeatSessionResponse,
    status_code=status.HTTP_201_CREATED,
)
def check_in(
    payload: SessionCheckInRequest,
    current_student: Student = Depends(get_current_student),
    db: Session = Depends(get_db),
    clock: ClockFn = Depends(get_clock),
) -> SeatSessionResponse:
    """Check into an available seat using its QR identifier."""
    return session_service.check_in_with_qr(
        db,
        student=current_student,
        raw_qr_input=payload.qr_token,
        now=clock(),
    )


@router.get("/active", response_model=ActiveSessionResponse)
def get_active_session(
    current_student: Student = Depends(get_current_student),
    db: Session = Depends(get_db),
    clock: ClockFn = Depends(get_clock),
) -> ActiveSessionResponse:
    """Retrieve the authenticated student's currently active seat session."""
    return session_service.get_active_session_for_student(
        db,
        student=current_student,
        now=clock(),
    )


@router.post("/reconfirm", response_model=SeatSessionResponse)
def reconfirm_active_session(
    payload: SessionReconfirmRequest | None = None,
    current_student: Student = Depends(get_current_student),
    db: Session = Depends(get_db),
    clock: ClockFn = Depends(get_clock),
) -> SeatSessionResponse:
    """Extend the student's active session by another two-hour validity window."""
    return session_service.reconfirm_session(
        db,
        student=current_student,
        raw_qr_input=payload.qr_token if payload else None,
        now=clock(),
    )


@router.post("/check-out", response_model=SeatSessionResponse)
def check_out_active_session(
    current_student: Student = Depends(get_current_student),
    db: Session = Depends(get_db),
    clock: ClockFn = Depends(get_clock),
) -> SeatSessionResponse:
    """Check out from the student's currently active seat session."""
    return session_service.check_out_session(
        db,
        student=current_student,
        now=clock(),
    )


@router.get("/{session_id}", response_model=SeatSessionResponse)
def get_session_details(
    session_id: int,
    current_student: Student = Depends(get_current_student),
    db: Session = Depends(get_db),
    clock: ClockFn = Depends(get_clock),
) -> SeatSessionResponse:
    """Retrieve details for a specific seat session owned by the student."""
    return session_service.get_session_detail(
        db,
        student=current_student,
        session_id=session_id,
        now=clock(),
    )


@router.post("/{session_id}/reconfirm", response_model=SeatSessionResponse)
def reconfirm_session_by_id(
    session_id: int,
    payload: SessionReconfirmRequest | None = None,
    current_student: Student = Depends(get_current_student),
    db: Session = Depends(get_db),
    clock: ClockFn = Depends(get_clock),
) -> SeatSessionResponse:
    """Reconfirm presence on a specific active session and extend by two hours."""
    return session_service.reconfirm_session(
        db,
        student=current_student,
        session_id=session_id,
        raw_qr_input=payload.qr_token if payload else None,
        now=clock(),
    )


@router.post("/{session_id}/check-out", response_model=SeatSessionResponse)
def check_out_session_by_id(
    session_id: int,
    current_student: Student = Depends(get_current_student),
    db: Session = Depends(get_db),
    clock: ClockFn = Depends(get_clock),
) -> SeatSessionResponse:
    """Check out of a specific active session and release its seat."""
    return session_service.check_out_session(
        db,
        student=current_student,
        session_id=session_id,
        now=clock(),
    )
