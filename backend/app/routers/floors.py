"""Floor endpoints."""

from fastapi import APIRouter, Depends, Query, Response, status
from sqlalchemy.orm import Session

from app.database import get_db
from app.schemas import (
    FloorCreateRequest,
    FloorResponse,
    FloorUpdateRequest,
    RoomCreateRequest,
    RoomOccupancySummary,
)
from app.services import layout as layout_service
from app.services.clock import ClockFn, get_clock
from app.services.sessions import expire_if_any_stale

router = APIRouter(prefix="/api/floors", tags=["Floors"])


@router.get("", response_model=list[FloorResponse])
def get_floors(
    db: Session = Depends(get_db),
    clock: ClockFn = Depends(get_clock),
) -> list[FloorResponse]:
    """Retrieve all configured floors and their seat counts."""
    expire_if_any_stale(db, now=clock())
    return layout_service.list_floors(db)


@router.post("", response_model=FloorResponse, status_code=status.HTTP_201_CREATED)
def create_floor(
    payload: FloorCreateRequest,
    db: Session = Depends(get_db),
) -> FloorResponse:
    """Create a new floor in the LRC layout."""
    return layout_service.create_floor(db, payload)


@router.patch("/{floor_id}", response_model=FloorResponse)
def patch_floor(
    floor_id: int,
    payload: FloorUpdateRequest,
    db: Session = Depends(get_db),
) -> FloorResponse:
    """Update editable floor metadata."""
    return layout_service.update_floor(db, floor_id, payload)


@router.delete("/{floor_id}", status_code=status.HTTP_204_NO_CONTENT)
def delete_floor(
    floor_id: int,
    force: bool = Query(default=False),
    db: Session = Depends(get_db),
) -> Response:
    """Delete a floor and its rooms, tables, and seats."""
    layout_service.delete_floor(db, floor_id, force=force)
    return Response(status_code=status.HTTP_204_NO_CONTENT)


@router.get("/{floor_id}/rooms", response_model=list[RoomOccupancySummary])
def get_rooms_by_floor(
    floor_id: int,
    db: Session = Depends(get_db),
    clock: ClockFn = Depends(get_clock),
) -> list[RoomOccupancySummary]:
    """Retrieve all reading rooms located on the given floor."""
    expire_if_any_stale(db, now=clock())
    return layout_service.list_rooms(db, floor_id=floor_id)


@router.post(
    "/{floor_id}/rooms",
    response_model=RoomOccupancySummary,
    status_code=status.HTTP_201_CREATED,
)
def add_room_to_floor(
    floor_id: int,
    payload: RoomCreateRequest,
    db: Session = Depends(get_db),
) -> RoomOccupancySummary:
    """Create a new reading room on the given floor."""
    return layout_service.create_room_in_floor(db, floor_id, payload)
