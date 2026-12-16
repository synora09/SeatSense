"""Layout, seat availability, and occupancy aggregation queries."""

from datetime import datetime

from fastapi import HTTPException, status
from sqlalchemy import select
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session, selectinload

from app.models import Floor, Room, Seat, SeatSession, StudyTable, generate_qr_token
from app.schemas import (
    FloorCreateRequest,
    FloorResponse,
    FloorUpdateRequest,
    LayoutConfigPayload,
    LayoutFloorConfig,
    LayoutImportResponse,
    LayoutRoomConfig,
    LayoutSeatConfig,
    LayoutTableConfig,
    OverallOccupancySummary,
    RoomCreateRequest,
    RoomOccupancySummary,
    RoomTablesResponse,
    RoomUpdateRequest,
    SeatAvailabilityResponse,
    SeatDetailResponse,
    SeatSummary,
    SeatUpdateRequest,
    TableCreateRequest,
    TableOccupancySummary,
    TableUpdateRequest,
    TableWithSeatsResponse,
)
from app.seed import (
    SAMPLE_DATA_DISCLAIMER,
    ActiveSessionConflictError,
    compute_seat_coordinates,
    replace_layout,
    seed_layout,
)


def _count_statuses(seats: list[Seat]) -> dict[str, int]:
    """Count seats by status dynamically from persisted seat records."""
    counts = {"available": 0, "occupied": 0, "reserved": 0, "maintenance": 0}
    for seat in seats:
        if seat.status in counts:
            counts[seat.status] += 1
    return counts


def _occupancy_rate(occupied: int, total: int) -> float:
    if total <= 0:
        return 0.0
    return round((occupied / total) * 100.0, 2)


def _build_table_summary(table: StudyTable) -> TableOccupancySummary:
    counts = _count_statuses(table.seats)
    total = len(table.seats)
    return TableOccupancySummary(
        table_id=table.id,
        room_id=table.room_id,
        table_code=table.table_code,
        label=table.label,
        capacity=table.capacity,  # type: ignore[arg-type]
        pos_x=table.pos_x,
        pos_y=table.pos_y,
        width=table.width,
        height=table.height,
        total_seats=total,
        available_seats=counts["available"],
        occupied_seats=counts["occupied"],
        reserved_seats=counts["reserved"],
        maintenance_seats=counts["maintenance"],
        occupancy_rate=_occupancy_rate(counts["occupied"], total),
        is_sample_data=table.is_sample_data,
    )


def _build_room_summary(room: Room) -> RoomOccupancySummary:
    counts = _count_statuses(room.seats)
    total = len(room.seats)
    return RoomOccupancySummary(
        room_id=room.id,
        floor_id=room.floor_id,
        floor_number=room.floor.floor_number,
        floor_name=room.floor.name,
        room_code=room.room_code,
        name=room.name,
        description=room.description,
        is_active=room.is_active,
        is_sample_data=room.is_sample_data,
        total_tables=len(room.tables),
        total_seats=total,
        available_seats=counts["available"],
        occupied_seats=counts["occupied"],
        reserved_seats=counts["reserved"],
        maintenance_seats=counts["maintenance"],
        occupancy_rate=_occupancy_rate(counts["occupied"], total),
    )


def list_floors(db: Session) -> list[FloorResponse]:
    """Return all floors with aggregated room and seat availability counts."""
    floors = db.scalars(
        select(Floor)
        .options(selectinload(Floor.rooms).selectinload(Room.seats))
        .order_by(Floor.floor_number)
    ).all()

    results: list[FloorResponse] = []
    for floor in floors:
        all_seats = [seat for room in floor.rooms for seat in room.seats]
        counts = _count_statuses(all_seats)
        results.append(
            FloorResponse(
                id=floor.id,
                floor_number=floor.floor_number,
                name=floor.name,
                description=floor.description,
                is_sample_data=floor.is_sample_data,
                total_rooms=len(floor.rooms),
                total_seats=len(all_seats),
                available_seats=counts["available"],
                occupied_seats=counts["occupied"],
            )
        )
    return results


def _build_floor_response(floor: Floor) -> FloorResponse:
    all_seats = [seat for room in floor.rooms for seat in room.seats]
    counts = _count_statuses(all_seats)
    return FloorResponse(
        id=floor.id,
        floor_number=floor.floor_number,
        name=floor.name,
        description=floor.description,
        is_sample_data=floor.is_sample_data,
        total_rooms=len(floor.rooms),
        total_seats=len(all_seats),
        available_seats=counts["available"],
        occupied_seats=counts["occupied"],
    )


def create_floor(db: Session, payload: FloorCreateRequest) -> FloorResponse:
    """Create a new floor in the LRC layout."""
    floor = Floor(
        floor_number=payload.floor_number,
        name=payload.name.strip(),
        description=payload.description.strip() if payload.description else None,
        is_sample_data=payload.is_sample_data,
    )
    db.add(floor)
    try:
        db.commit()
    except IntegrityError as exc:
        db.rollback()
        raise HTTPException(
            status_code=status.HTTP_409_CONFLICT,
            detail="Floor number or name already exists.",
        ) from exc

    refreshed = db.scalar(
        select(Floor)
        .where(Floor.id == floor.id)
        .options(selectinload(Floor.rooms).selectinload(Room.seats))
    )
    assert refreshed is not None
    return _build_floor_response(refreshed)


def update_floor(db: Session, floor_id: int, payload: FloorUpdateRequest) -> FloorResponse:
    """Update editable metadata on an existing floor."""
    floor = db.scalar(
        select(Floor)
        .where(Floor.id == floor_id)
        .options(selectinload(Floor.rooms).selectinload(Room.seats))
    )
    if floor is None:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail=f"Floor {floor_id} not found.",
        )
    if payload.floor_number is not None:
        floor.floor_number = payload.floor_number
    if payload.name is not None:
        floor.name = payload.name.strip()
    if payload.description is not None:
        floor.description = payload.description.strip()
    if payload.is_sample_data is not None:
        floor.is_sample_data = payload.is_sample_data

    try:
        db.commit()
    except IntegrityError as exc:
        db.rollback()
        raise HTTPException(
            status_code=status.HTTP_409_CONFLICT,
            detail="Floor number or name already exists.",
        ) from exc

    db.refresh(floor)
    return _build_floor_response(floor)


def delete_floor(db: Session, floor_id: int, *, force: bool = False) -> None:
    """Delete a floor and its child rooms, tables, and seats."""
    floor = db.scalar(select(Floor).where(Floor.id == floor_id))
    if floor is None:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail=f"Floor {floor_id} not found.",
        )
    if not force:
        active_id = db.scalar(
            select(SeatSession.id)
            .join(Seat, SeatSession.seat_id == Seat.id)
            .join(Room, Seat.room_id == Room.id)
            .where(Room.floor_id == floor_id, SeatSession.status == "active")
            .limit(1)
        )
        if active_id is not None:
            raise HTTPException(
                status_code=status.HTTP_409_CONFLICT,
                detail="Cannot delete floor while active seat sessions exist.",
            )
    db.delete(floor)
    db.commit()


def list_rooms(db: Session, floor_id: int | None = None) -> list[RoomOccupancySummary]:
    """Return rooms (optionally filtered by floor_id) with live occupancy summaries."""
    if floor_id is not None:
        floor_exists = db.scalar(select(Floor.id).where(Floor.id == floor_id))
        if floor_exists is None:
            raise HTTPException(
                status_code=status.HTTP_404_NOT_FOUND,
                detail=f"Floor {floor_id} not found.",
            )

    stmt = (
        select(Room)
        .options(
            selectinload(Room.floor),
            selectinload(Room.tables),
            selectinload(Room.seats),
        )
        .order_by(Room.floor_id, Room.id)
    )
    if floor_id is not None:
        stmt = stmt.where(Room.floor_id == floor_id)

    rooms = db.scalars(stmt).all()
    return [_build_room_summary(room) for room in rooms]


def get_room_occupancy(db: Session, room_id: int) -> RoomOccupancySummary:
    """Return live occupancy summary for a single room."""
    room = db.scalar(
        select(Room)
        .where(Room.id == room_id)
        .options(
            selectinload(Room.floor),
            selectinload(Room.tables),
            selectinload(Room.seats),
        )
    )
    if room is None:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail=f"Room {room_id} not found.",
        )
    return _build_room_summary(room)


def get_room_tables_and_seats(db: Session, room_id: int) -> RoomTablesResponse:
    """Return a room's occupancy summary along with its tables and seats."""
    room = db.scalar(
        select(Room)
        .where(Room.id == room_id)
        .options(
            selectinload(Room.floor),
            selectinload(Room.tables).selectinload(StudyTable.seats),
            selectinload(Room.seats),
        )
    )
    if room is None:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail=f"Room {room_id} not found.",
        )

    tables_payload: list[TableWithSeatsResponse] = []
    for table in room.tables:
        summary = _build_table_summary(table)
        tables_payload.append(
            TableWithSeatsResponse(
                **summary.model_dump(),
                seats=[SeatSummary.model_validate(seat) for seat in table.seats],
            )
        )

    return RoomTablesResponse(
        room=_build_room_summary(room),
        tables=tables_payload,
    )


def update_room(db: Session, room_id: int, payload: RoomUpdateRequest) -> RoomOccupancySummary:
    """Update editable room metadata."""
    room = db.scalar(select(Room).where(Room.id == room_id))
    if room is None:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail=f"Room {room_id} not found.",
        )
    if payload.name is not None:
        room.name = payload.name.strip()
    if payload.description is not None:
        room.description = payload.description.strip()
    if payload.is_active is not None:
        room.is_active = payload.is_active
    db.commit()
    return get_room_occupancy(db, room_id)


def create_room_in_floor(
    db: Session,
    floor_id: int,
    payload: RoomCreateRequest,
) -> RoomOccupancySummary:
    """Create a new reading room on an existing floor."""
    floor = db.scalar(select(Floor).where(Floor.id == floor_id))
    if floor is None:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail=f"Floor {floor_id} not found.",
        )
    room = Room(
        floor_id=floor.id,
        room_code=payload.room_code.strip(),
        name=payload.name.strip(),
        description=payload.description.strip() if payload.description else None,
        is_active=payload.is_active,
        is_sample_data=(
            floor.is_sample_data if payload.is_sample_data is None else payload.is_sample_data
        ),
    )
    db.add(room)
    try:
        db.commit()
    except IntegrityError as exc:
        db.rollback()
        raise HTTPException(
            status_code=status.HTTP_409_CONFLICT,
            detail="Room code already exists.",
        ) from exc
    return get_room_occupancy(db, room.id)


def delete_room(db: Session, room_id: int, *, force: bool = False) -> None:
    """Delete a reading room and its child tables and seats."""
    room = db.scalar(select(Room).where(Room.id == room_id))
    if room is None:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail=f"Room {room_id} not found.",
        )
    if not force:
        active_id = db.scalar(
            select(SeatSession.id)
            .join(Seat, SeatSession.seat_id == Seat.id)
            .where(Seat.room_id == room_id, SeatSession.status == "active")
            .limit(1)
        )
        if active_id is not None:
            raise HTTPException(
                status_code=status.HTTP_409_CONFLICT,
                detail="Cannot delete room while active seat sessions exist.",
            )
    db.delete(room)
    db.commit()


def get_table_occupancy(db: Session, table_id: int) -> TableWithSeatsResponse:
    """Return capacity, live occupancy, and seats for a single table."""
    table = db.scalar(
        select(StudyTable)
        .where(StudyTable.id == table_id)
        .options(selectinload(StudyTable.seats))
    )
    if table is None:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail=f"Table {table_id} not found.",
        )
    summary = _build_table_summary(table)
    return TableWithSeatsResponse(
        **summary.model_dump(),
        seats=[SeatSummary.model_validate(seat) for seat in table.seats],
    )


def create_table_in_room(
    db: Session,
    room_id: int,
    payload: TableCreateRequest,
) -> TableWithSeatsResponse:
    """Create a new table (4, 6, or 8 seats) inside a room and generate its seats."""
    room = db.scalar(select(Room).where(Room.id == room_id))
    if room is None:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail=f"Room {room_id} not found.",
        )

    table = StudyTable(
        room_id=room.id,
        table_code=payload.table_code.strip(),
        label=payload.label.strip(),
        capacity=payload.capacity,
        pos_x=payload.pos_x,
        pos_y=payload.pos_y,
        width=payload.width,
        height=payload.height,
        is_sample_data=room.is_sample_data,
    )
    db.add(table)
    try:
        db.flush()
        prefix = (payload.seat_prefix or f"{room.room_code}-{table.table_code}").strip()
        if payload.seats:
            seat_entries = [
                {
                    "seat_number": seat.seat_number,
                    "seat_code": (seat.seat_code or f"{prefix}-S{seat.seat_number}").strip(),
                    "pos_x": seat.pos_x,
                    "pos_y": seat.pos_y,
                    "status": seat.status,
                }
                for seat in payload.seats
            ]
        else:
            seat_entries = []
            for seat_num in range(1, table.capacity + 1):
                sx, sy = compute_seat_coordinates(
                    table.pos_x,
                    table.pos_y,
                    table.width,
                    table.height,
                    table.capacity,
                    seat_num,
                )
                seat_entries.append(
                    {
                        "seat_number": seat_num,
                        "seat_code": f"{prefix}-S{seat_num}",
                        "pos_x": sx,
                        "pos_y": sy,
                        "status": "available",
                    }
                )

        for entry in seat_entries:
            db.add(
                Seat(
                    table_id=table.id,
                    room_id=room.id,
                    seat_code=entry["seat_code"],
                    seat_number=entry["seat_number"],
                    pos_x=entry["pos_x"],
                    pos_y=entry["pos_y"],
                    qr_token=generate_qr_token(),
                    status=entry["status"],
                    is_sample_data=room.is_sample_data,
                )
            )
        db.commit()
    except IntegrityError as exc:
        db.rollback()
        raise HTTPException(
            status_code=status.HTTP_409_CONFLICT,
            detail="Table code or generated seat code already exists.",
        ) from exc

    return get_table_occupancy(db, table.id)


def update_table(
    db: Session,
    table_id: int,
    payload: TableUpdateRequest,
) -> TableWithSeatsResponse:
    """Update editable table label or map coordinates."""
    table = db.scalar(select(StudyTable).where(StudyTable.id == table_id))
    if table is None:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail=f"Table {table_id} not found.",
        )
    if payload.label is not None:
        table.label = payload.label.strip()
    if payload.pos_x is not None:
        table.pos_x = payload.pos_x
    if payload.pos_y is not None:
        table.pos_y = payload.pos_y
    if payload.width is not None:
        table.width = payload.width
    if payload.height is not None:
        table.height = payload.height
    db.commit()
    return get_table_occupancy(db, table_id)


def delete_table(db: Session, table_id: int, *, force: bool = False) -> None:
    """Delete a study table and its child seats."""
    table = db.scalar(select(StudyTable).where(StudyTable.id == table_id))
    if table is None:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail=f"Table {table_id} not found.",
        )
    if not force:
        active_id = db.scalar(
            select(SeatSession.id)
            .join(Seat, SeatSession.seat_id == Seat.id)
            .where(Seat.table_id == table_id, SeatSession.status == "active")
            .limit(1)
        )
        if active_id is not None:
            raise HTTPException(
                status_code=status.HTTP_409_CONFLICT,
                detail="Cannot delete table while active seat sessions exist.",
            )
    db.delete(table)
    db.commit()


def list_seats(
    db: Session,
    room_id: int | None = None,
    status_filter: str | None = None,
) -> list[SeatSummary]:
    """List seats optionally filtered by room_id and/or status."""
    stmt = select(Seat).order_by(Seat.id)
    if room_id is not None:
        stmt = stmt.where(Seat.room_id == room_id)
    if status_filter is not None:
        stmt = stmt.where(Seat.status == status_filter)
    seats = db.scalars(stmt).all()
    return [SeatSummary.model_validate(seat) for seat in seats]


def get_seat_detail(db: Session, seat_id: int) -> SeatDetailResponse:
    """Return full structural details for a seat without exposing student PII."""
    seat = db.scalar(
        select(Seat)
        .where(Seat.id == seat_id)
        .options(
            selectinload(Seat.table),
            selectinload(Seat.room).selectinload(Room.floor),
        )
    )
    if seat is None:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail=f"Seat {seat_id} not found.",
        )
    return SeatDetailResponse(
        id=seat.id,
        table_id=seat.table_id,
        room_id=seat.room_id,
        seat_code=seat.seat_code,
        seat_number=seat.seat_number,
        pos_x=seat.pos_x,
        pos_y=seat.pos_y,
        status=seat.status,  # type: ignore[arg-type]
        last_verified_at=seat.last_verified_at,
        is_sample_data=seat.is_sample_data,
        table_code=seat.table.table_code,
        table_label=seat.table.label,
        room_code=seat.room.room_code,
        room_name=seat.room.name,
        floor_id=seat.room.floor.id,
        floor_number=seat.room.floor.floor_number,
        floor_name=seat.room.floor.name,
    )


def get_seat_availability(db: Session, seat_id: int) -> SeatAvailabilityResponse:
    """Return current availability state and active expiry timestamp for a seat."""
    seat = db.scalar(select(Seat).where(Seat.id == seat_id))
    if seat is None:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail=f"Seat {seat_id} not found.",
        )

    active_expires: datetime | None = None
    if seat.status == "occupied":
        active_session = db.scalar(
            select(SeatSession).where(
                SeatSession.seat_id == seat.id,
                SeatSession.status == "active",
            )
        )
        if active_session is not None:
            active_expires = active_session.expires_at

    return SeatAvailabilityResponse(
        seat_id=seat.id,
        seat_code=seat.seat_code,
        status=seat.status,  # type: ignore[arg-type]
        is_available=seat.status == "available",
        last_verified_at=seat.last_verified_at,
        active_session_expires_at=active_expires,
    )


def update_seat(db: Session, seat_id: int, payload: SeatUpdateRequest) -> SeatDetailResponse:
    """Update editable seat code, coordinates, or maintenance status."""
    seat = db.scalar(select(Seat).where(Seat.id == seat_id))
    if seat is None:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail=f"Seat {seat_id} not found.",
        )
    if payload.seat_code is not None:
        seat.seat_code = payload.seat_code.strip()
    if payload.pos_x is not None:
        seat.pos_x = payload.pos_x
    if payload.pos_y is not None:
        seat.pos_y = payload.pos_y
    if payload.status is not None:
        seat.status = payload.status

    try:
        db.commit()
    except IntegrityError as exc:
        db.rollback()
        raise HTTPException(
            status_code=status.HTTP_409_CONFLICT,
            detail="Seat code already exists.",
        ) from exc

    return get_seat_detail(db, seat_id)


def get_overall_occupancy_summary(db: Session) -> OverallOccupancySummary:
    """Compute overall and room-wise occupancy across the entire LRC."""
    floors_count = len(db.scalars(select(Floor.id)).all())
    rooms = list_rooms(db)
    total_tables = sum(r.total_tables for r in rooms)
    total_seats = sum(r.total_seats for r in rooms)
    available = sum(r.available_seats for r in rooms)
    occupied = sum(r.occupied_seats for r in rooms)
    reserved = sum(r.reserved_seats for r in rooms)
    maintenance = sum(r.maintenance_seats for r in rooms)
    is_sample = any(r.is_sample_data for r in rooms)

    return OverallOccupancySummary(
        total_floors=floors_count,
        total_rooms=len(rooms),
        total_tables=total_tables,
        total_seats=total_seats,
        available_seats=available,
        occupied_seats=occupied,
        reserved_seats=reserved,
        maintenance_seats=maintenance,
        occupancy_rate=_occupancy_rate(occupied, total_seats),
        is_sample_layout=is_sample,
        data_notice=(
            SAMPLE_DATA_DISCLAIMER
            if is_sample
            else "Configured LRC layout."
        ),
        rooms=rooms,
    )


def export_layout_config(db: Session) -> LayoutConfigPayload:
    """Export the current database layout as a portable JSON configuration payload."""
    floors = db.scalars(
        select(Floor)
        .options(
            selectinload(Floor.rooms)
            .selectinload(Room.tables)
            .selectinload(StudyTable.seats)
        )
        .order_by(Floor.floor_number)
    ).all()

    if not floors:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail="No layout floors are configured in the database.",
        )

    is_sample = any(floor.is_sample_data for floor in floors)
    floor_configs: list[LayoutFloorConfig] = []
    for floor in floors:
        room_configs: list[LayoutRoomConfig] = []
        for room in floor.rooms:
            table_configs: list[LayoutTableConfig] = []
            for table in room.tables:
                seat_configs = [
                    LayoutSeatConfig(
                        seat_number=seat.seat_number,
                        seat_code=seat.seat_code,
                        pos_x=seat.pos_x,
                        pos_y=seat.pos_y,
                        status=seat.status,  # type: ignore[arg-type]
                    )
                    for seat in table.seats
                ]
                table_configs.append(
                    LayoutTableConfig(
                        table_code=table.table_code,
                        label=table.label,
                        capacity=table.capacity,  # type: ignore[arg-type]
                        pos_x=table.pos_x,
                        pos_y=table.pos_y,
                        width=table.width,
                        height=table.height,
                        seats=seat_configs if len(seat_configs) == table.capacity else None,
                    )
                )
            room_configs.append(
                LayoutRoomConfig(
                    room_code=room.room_code,
                    name=room.name,
                    description=room.description,
                    is_active=room.is_active,
                    tables=table_configs,
                )
            )
        floor_configs.append(
            LayoutFloorConfig(
                floor_number=floor.floor_number,
                name=floor.name,
                description=floor.description,
                rooms=room_configs,
            )
        )

    return LayoutConfigPayload(
        layout_name=(
            "Sample LRC Layout (Temporary Fictional Data)"
            if is_sample
            else "Configured LRC Layout"
        ),
        version="1.0",
        is_sample_data=is_sample,
        disclaimer=SAMPLE_DATA_DISCLAIMER if is_sample else None,
        floors=floor_configs,
    )


def import_layout_config(
    db: Session,
    payload: LayoutConfigPayload,
    *,
    replace: bool = True,
    force: bool = False,
) -> LayoutImportResponse:
    """Import or replace the entire LRC layout from a configurable JSON payload."""
    try:
        if replace:
            counts = replace_layout(
                db,
                payload,
                force=force,
                include_demo_students=False,
            )
            action_word = "replaced"
        else:
            floors_data = [floor.model_dump() for floor in payload.floors]
            counts = seed_layout(
                db,
                layout_floors=floors_data,
                include_demo_students=False,
                is_sample=payload.is_sample_data,
            )
            action_word = "merged"
    except ActiveSessionConflictError as exc:
        raise HTTPException(
            status_code=status.HTTP_409_CONFLICT,
            detail=str(exc),
        ) from exc
    except IntegrityError as exc:
        db.rollback()
        raise HTTPException(
            status_code=status.HTTP_409_CONFLICT,
            detail="Layout contains conflicting floor, room, table, or seat identifiers.",
        ) from exc

    return LayoutImportResponse(
        layout_name=payload.layout_name,
        replaced=replace,
        is_sample_data=payload.is_sample_data,
        floors_created=counts["floors_created"],
        rooms_created=counts["rooms_created"],
        tables_created=counts["tables_created"],
        seats_created=counts["seats_created"],
        message=(
            f"Layout '{payload.layout_name}' {action_word} successfully "
            f"(is_sample_data={payload.is_sample_data})."
        ),
    )
