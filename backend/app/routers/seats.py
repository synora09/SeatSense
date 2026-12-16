"""Seat endpoints."""

from fastapi import APIRouter, Depends, Query
from sqlalchemy.orm import Session

from app.database import get_db
from app.schemas import (
    SeatAvailabilityResponse,
    SeatDetailResponse,
    SeatStatusType,
    SeatSummary,
    SeatUpdateRequest,
)
from app.services import layout as layout_service
from app.services.clock import ClockFn, get_clock
from app.services.sessions import expire_if_any_stale

router = APIRouter(prefix="/api/seats", tags=["Seats"])


@router.get("", response_model=list[SeatSummary])
def get_seats(
    room_id: int | None = Query(default=None),
    status: SeatStatusType | None = Query(default=None),
    db: Session = Depends(get_db),
    clock: ClockFn = Depends(get_clock),
) -> list[SeatSummary]:
    """List seats, optionally filtered by room_id or availability status."""
    expire_if_any_stale(db, now=clock())
    return layout_service.list_seats(db, room_id=room_id, status_filter=status)


@router.get("/{seat_id}", response_model=SeatDetailResponse)
def get_seat_detail(
    seat_id: int,
    db: Session = Depends(get_db),
    clock: ClockFn = Depends(get_clock),
) -> SeatDetailResponse:
    """Retrieve full layout details for an individual seat."""
    expire_if_any_stale(db, now=clock())
    return layout_service.get_seat_detail(db, seat_id)


@router.get("/{seat_id}/availability", response_model=SeatAvailabilityResponse)
def get_seat_availability(
    seat_id: int,
    db: Session = Depends(get_db),
    clock: ClockFn = Depends(get_clock),
) -> SeatAvailabilityResponse:
    """Retrieve live availability state for a single seat."""
    expire_if_any_stale(db, now=clock())
    return layout_service.get_seat_availability(db, seat_id)


@router.patch("/{seat_id}", response_model=SeatDetailResponse)
def patch_seat(
    seat_id: int,
    payload: SeatUpdateRequest,
    db: Session = Depends(get_db),
) -> SeatDetailResponse:
    """Update editable seat code, coordinates, or status."""
    return layout_service.update_seat(db, seat_id, payload)
