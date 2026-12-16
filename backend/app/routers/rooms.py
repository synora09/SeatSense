"""Room and occupancy summary endpoints."""

from fastapi import APIRouter, Depends, Query, Response, status
from sqlalchemy.orm import Session

from app.database import get_db
from app.schemas import (
    OverallOccupancySummary,
    RoomOccupancySummary,
    RoomTablesResponse,
    RoomUpdateRequest,
    TableCreateRequest,
    TableWithSeatsResponse,
)
from app.services import layout as layout_service
from app.services.clock import ClockFn, get_clock
from app.services.sessions import expire_if_any_stale

router = APIRouter(tags=["Rooms & Occupancy"])


@router.get("/api/rooms", response_model=list[RoomOccupancySummary])
def get_rooms(
    floor_id: int | None = Query(default=None),
    db: Session = Depends(get_db),
    clock: ClockFn = Depends(get_clock),
) -> list[RoomOccupancySummary]:
    """Retrieve all rooms, optionally filtered by floor_id."""
    expire_if_any_stale(db, now=clock())
    return layout_service.list_rooms(db, floor_id=floor_id)


@router.get("/api/rooms/{room_id}/tables", response_model=RoomTablesResponse)
def get_room_tables(
    room_id: int,
    db: Session = Depends(get_db),
    clock: ClockFn = Depends(get_clock),
) -> RoomTablesResponse:
    """Retrieve tables and individual seats inside a room."""
    expire_if_any_stale(db, now=clock())
    return layout_service.get_room_tables_and_seats(db, room_id)


@router.get("/api/rooms/{room_id}/occupancy", response_model=RoomOccupancySummary)
def get_room_occupancy(
    room_id: int,
    db: Session = Depends(get_db),
    clock: ClockFn = Depends(get_clock),
) -> RoomOccupancySummary:
    """Retrieve live occupancy summary for a single room."""
    expire_if_any_stale(db, now=clock())
    return layout_service.get_room_occupancy(db, room_id)


@router.patch("/api/rooms/{room_id}", response_model=RoomOccupancySummary)
def patch_room(
    room_id: int,
    payload: RoomUpdateRequest,
    db: Session = Depends(get_db),
) -> RoomOccupancySummary:
    """Update editable room metadata."""
    return layout_service.update_room(db, room_id, payload)


@router.delete("/api/rooms/{room_id}", status_code=status.HTTP_204_NO_CONTENT)
def delete_room(
    room_id: int,
    force: bool = Query(default=False),
    db: Session = Depends(get_db),
) -> Response:
    """Delete a reading room and its tables and seats."""
    layout_service.delete_room(db, room_id, force=force)
    return Response(status_code=status.HTTP_204_NO_CONTENT)


@router.post(
    "/api/rooms/{room_id}/tables",
    response_model=TableWithSeatsResponse,
    status_code=status.HTTP_201_CREATED,
)
def add_table_to_room(
    room_id: int,
    payload: TableCreateRequest,
    db: Session = Depends(get_db),
) -> TableWithSeatsResponse:
    """Create a 4-, 6-, or 8-seat table inside a room."""
    return layout_service.create_table_in_room(db, room_id, payload)


@router.get("/api/occupancy/summary", response_model=OverallOccupancySummary)
def get_overall_occupancy(
    db: Session = Depends(get_db),
    clock: ClockFn = Depends(get_clock),
) -> OverallOccupancySummary:
    """Retrieve building-wide and room-wise live occupancy summaries."""
    expire_if_any_stale(db, now=clock())
    return layout_service.get_overall_occupancy_summary(db)
