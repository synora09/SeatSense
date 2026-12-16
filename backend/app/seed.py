"""Idempotent database initialization and configurable LRC layout loader.

IMPORTANT:
The default layout in `backend/layouts/sample_lrc_layout.json` contains fictional
sample floors, rooms, table counts, seat counts, and coordinates for Milestone 1
demonstration and testing. Replace it via `LAYOUT_CONFIG_PATH`, CLI `--replace`,
or `PUT /api/layout` with verified ABV-IIITM LRC layout data without altering
the database schema.
"""

import argparse
import json
import os
from pathlib import Path
from typing import Any

from sqlalchemy import delete, select
from sqlalchemy.orm import Session

from app.config import BACKEND_DIR, get_settings
from app.database import SessionLocal, init_db
from app.models import Floor, Room, Seat, SeatSession, Student, StudyTable, generate_qr_token
from app.schemas import LayoutConfigPayload
from app.security import hash_password

SAMPLE_LAYOUT_PATH = BACKEND_DIR / "layouts" / "sample_lrc_layout.json"
SAMPLE_DATA_DISCLAIMER = (
    "SAMPLE DATA ONLY: Fictional floors, rooms, tables, and seat coordinates for "
    "demonstration and testing. Not actual ABV-IIITM Gwalior LRC layout."
)

SAMPLE_STUDENTS: list[dict[str, str]] = [
    {
        "roll_number": "2026BCS001",
        "display_name": "Demo Student 1",
        "password": "seatsense-demo",
    },
    {
        "roll_number": "2026BCS002",
        "display_name": "Demo Student 2",
        "password": "seatsense-demo",
    },
    {
        "roll_number": "2026IMT003",
        "display_name": "Demo Student 3",
        "password": "seatsense-demo",
    },
]


class ActiveSessionConflictError(RuntimeError):
    """Raised when attempting to replace a layout while active seat sessions exist."""


def resolve_layout_config_path(config_path: str | Path | None = None) -> Path:
    """Resolve explicit path, env override, or default sample layout JSON path."""
    if config_path is not None:
        candidate = Path(config_path)
        return candidate if candidate.is_absolute() else (BACKEND_DIR / candidate)

    env_override = os.getenv("LAYOUT_CONFIG_PATH", "").strip()
    if env_override:
        candidate = Path(env_override)
        return candidate if candidate.is_absolute() else (BACKEND_DIR / candidate)

    return get_settings().layout_config_path


def load_layout_config(config_path: str | Path | None = None) -> LayoutConfigPayload:
    """Load and validate a configurable LRC layout JSON file."""
    target_path = resolve_layout_config_path(config_path)
    raw_data = json.loads(target_path.read_text(encoding="utf-8"))
    return LayoutConfigPayload.model_validate(raw_data)


def _load_default_sample_floors() -> list[dict[str, Any]]:
    payload = load_layout_config(SAMPLE_LAYOUT_PATH)
    return [floor.model_dump() for floor in payload.floors]


SAMPLE_FLOORS: list[dict[str, Any]] = _load_default_sample_floors()


def compute_seat_coordinates(
    table_pos_x: float,
    table_pos_y: float,
    table_width: float,
    table_height: float,
    capacity: int,
    seat_number: int,
) -> tuple[float, float]:
    """Calculate neat seat coordinates around horizontal or vertical rectangular tables."""
    per_side = capacity // 2
    idx = seat_number - 1
    is_first_side = idx < per_side
    slot = idx if is_first_side else idx - per_side

    if table_height > table_width:
        spacing = table_height / (per_side + 1)
        x = round(table_pos_x - 18.0 if is_first_side else table_pos_x + table_width + 18.0, 2)
        y = round(table_pos_y + spacing * (slot + 1), 2)
        return x, y

    spacing = table_width / (per_side + 1)
    x = round(table_pos_x + spacing * (slot + 1), 2)
    y = round(table_pos_y - 18.0 if is_first_side else table_pos_y + table_height + 18.0, 2)
    return x, y


def _normalize_floors_spec(
    layout_floors: list[dict[str, Any]] | None,
    layout_path: str | Path | None,
    is_sample: bool | None,
) -> tuple[list[dict[str, Any]], bool]:
    if layout_floors is not None:
        return layout_floors, True if is_sample is None else is_sample

    config = load_layout_config(layout_path)
    floors_data = [floor.model_dump() for floor in config.floors]
    effective_is_sample = config.is_sample_data if is_sample is None else is_sample
    return floors_data, effective_is_sample


def _seed_floors_into_session(
    db: Session,
    floors_spec: list[dict[str, Any]],
    is_sample: bool,
) -> dict[str, int]:
    counts = {
        "floors_created": 0,
        "rooms_created": 0,
        "tables_created": 0,
        "seats_created": 0,
    }

    for floor_spec in floors_spec:
        floor = db.scalar(
            select(Floor).where(Floor.floor_number == floor_spec["floor_number"])
        )
        if floor is None:
            floor = Floor(
                floor_number=floor_spec["floor_number"],
                name=floor_spec["name"],
                description=floor_spec.get("description"),
                is_sample_data=is_sample,
            )
            db.add(floor)
            db.flush()
            counts["floors_created"] += 1

        for room_spec in floor_spec.get("rooms", []):
            room = db.scalar(
                select(Room).where(Room.room_code == room_spec["room_code"])
            )
            if room is None:
                room = Room(
                    floor_id=floor.id,
                    room_code=room_spec["room_code"],
                    name=room_spec["name"],
                    description=room_spec.get("description"),
                    is_active=room_spec.get("is_active", True),
                    is_sample_data=is_sample,
                )
                db.add(room)
                db.flush()
                counts["rooms_created"] += 1

            for table_spec in room_spec.get("tables", []):
                table = db.scalar(
                    select(StudyTable).where(
                        StudyTable.room_id == room.id,
                        StudyTable.table_code == table_spec["table_code"],
                    )
                )
                if table is None:
                    table = StudyTable(
                        room_id=room.id,
                        table_code=table_spec["table_code"],
                        label=table_spec["label"],
                        capacity=table_spec["capacity"],
                        pos_x=table_spec.get("pos_x", 0.0),
                        pos_y=table_spec.get("pos_y", 0.0),
                        width=table_spec.get("width", 140.0),
                        height=table_spec.get("height", 90.0),
                        is_sample_data=is_sample,
                    )
                    db.add(table)
                    db.flush()
                    counts["tables_created"] += 1

                prefix = (table_spec.get("seat_prefix") or f"{room.room_code}-{table.table_code}").strip()
                custom_seats = table_spec.get("seats")
                if custom_seats:
                    seat_specs = custom_seats
                else:
                    seat_specs = []
                    for seat_num in range(1, table.capacity + 1):
                        sx, sy = compute_seat_coordinates(
                            table.pos_x,
                            table.pos_y,
                            table.width,
                            table.height,
                            table.capacity,
                            seat_num,
                        )
                        seat_specs.append(
                            {
                                "seat_number": seat_num,
                                "seat_code": f"{prefix}-S{seat_num}",
                                "pos_x": sx,
                                "pos_y": sy,
                                "status": "available",
                            }
                        )

                for seat_spec in seat_specs:
                    seat_num = seat_spec["seat_number"]
                    seat_code = (seat_spec.get("seat_code") or f"{prefix}-S{seat_num}").strip()
                    seat = db.scalar(select(Seat).where(Seat.seat_code == seat_code))
                    if seat is None:
                        db.add(
                            Seat(
                                table_id=table.id,
                                room_id=room.id,
                                seat_code=seat_code,
                                seat_number=seat_num,
                                pos_x=seat_spec["pos_x"],
                                pos_y=seat_spec["pos_y"],
                                qr_token=generate_qr_token(),
                                status=seat_spec.get("status", "available"),
                                is_sample_data=is_sample,
                            )
                        )
                        counts["seats_created"] += 1

    return counts


def _seed_demo_students(db: Session) -> int:
    created = 0
    for student_spec in SAMPLE_STUDENTS:
        existing = db.scalar(
            select(Student).where(Student.roll_number == student_spec["roll_number"])
        )
        if existing is None:
            db.add(
                Student(
                    roll_number=student_spec["roll_number"],
                    display_name=student_spec["display_name"],
                    password_hash=hash_password(student_spec["password"]),
                )
            )
            created += 1
    return created


def seed_layout(
    db: Session,
    layout_floors: list[dict[str, Any]] | None = None,
    include_demo_students: bool = True,
    is_sample: bool | None = None,
    layout_path: str | Path | None = None,
) -> dict[str, int]:
    """Idempotently seed floors, rooms, tables, seats, and optional demo students.

    Existing records matched by floor_number, room_code, table_code, seat_code,
    or roll_number are preserved so repeated runs never create duplicates or
    overwrite existing seat QR tokens.
    """
    floors_spec, effective_is_sample = _normalize_floors_spec(
        layout_floors=layout_floors,
        layout_path=layout_path,
        is_sample=is_sample,
    )
    counts = _seed_floors_into_session(db, floors_spec, effective_is_sample)
    counts["students_created"] = _seed_demo_students(db) if include_demo_students else 0
    db.commit()
    return counts


def replace_layout(
    db: Session,
    layout_config: LayoutConfigPayload,
    *,
    force: bool = False,
    include_demo_students: bool = False,
) -> dict[str, int]:
    """Atomically replace all floors, rooms, tables, and seats with a new layout config.

    Validates the configuration before mutating the database and preserves the
    database schema untouched.
    """
    active_session_id = db.scalar(
        select(SeatSession.id).where(SeatSession.status == "active").limit(1)
    )
    if active_session_id is not None and not force:
        raise ActiveSessionConflictError(
            "Cannot replace layout while active seat sessions exist. Pass force=true to override."
        )

    floors_spec = [floor.model_dump() for floor in layout_config.floors]
    try:
        db.execute(delete(SeatSession))
        db.execute(delete(Seat))
        db.execute(delete(StudyTable))
        db.execute(delete(Room))
        db.execute(delete(Floor))
        db.flush()

        counts = _seed_floors_into_session(db, floors_spec, layout_config.is_sample_data)
        counts["students_created"] = _seed_demo_students(db) if include_demo_students else 0
        db.commit()
    except Exception:
        db.rollback()
        raise

    return counts


def main() -> None:
    """CLI entrypoint to seed or replace the LRC layout from a JSON config file."""
    parser = argparse.ArgumentParser(description="Seed or replace the SeatSense LRC layout.")
    parser.add_argument(
        "--config",
        type=str,
        default=None,
        help="Path to a JSON layout configuration file (defaults to LAYOUT_CONFIG_PATH).",
    )
    parser.add_argument(
        "--replace",
        action="store_true",
        help="Replace existing floors, rooms, tables, and seats with the configured layout.",
    )
    parser.add_argument(
        "--force",
        action="store_true",
        help="Allow --replace even when active seat sessions exist.",
    )
    parser.add_argument(
        "--no-students",
        action="store_true",
        help="Skip creating demo student accounts.",
    )
    args = parser.parse_args()

    init_db()
    db = SessionLocal()
    try:
        if args.replace:
            config = load_layout_config(args.config)
            counts = replace_layout(
                db,
                config,
                force=args.force,
                include_demo_students=not args.no_students,
            )
            mode = "replaced"
        else:
            counts = seed_layout(
                db,
                include_demo_students=not args.no_students,
                layout_path=args.config,
            )
            mode = "seeded"
        print(f"Layout {mode}: {counts}")
    finally:
        db.close()


if __name__ == "__main__":
    main()
