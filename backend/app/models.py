"""SQLAlchemy ORM models for SeatSense."""

from datetime import datetime, timezone
import uuid

from sqlalchemy import (
    Boolean,
    CheckConstraint,
    DateTime,
    Float,
    ForeignKey,
    Index,
    Integer,
    String,
    UniqueConstraint,
    text,
)
from sqlalchemy.orm import Mapped, mapped_column, relationship
from sqlalchemy.types import TypeDecorator

from app.database import Base

ALLOWED_TABLE_CAPACITIES = (4, 6, 8)
ALLOWED_SEAT_STATUSES = ("available", "occupied", "reserved", "maintenance")
ALLOWED_SESSION_STATUSES = ("active", "completed", "expired")


class UTCDateTime(TypeDecorator):
    """Store UTC datetimes consistently and always return timezone-aware UTC."""

    impl = DateTime(timezone=True)
    cache_ok = True

    def process_bind_param(self, value: datetime | None, dialect: object) -> datetime | None:
        if value is None:
            return None
        if value.tzinfo is None:
            return value.replace(tzinfo=timezone.utc)
        return value.astimezone(timezone.utc)

    def process_result_value(self, value: datetime | None, dialect: object) -> datetime | None:
        if value is None:
            return None
        if value.tzinfo is None:
            return value.replace(tzinfo=timezone.utc)
        return value.astimezone(timezone.utc)


def utc_now() -> datetime:
    """Return the current timezone-aware UTC timestamp."""
    return datetime.now(timezone.utc)


def generate_qr_token() -> str:
    """Generate a stable, unguessable QR identifier for a seat."""
    return f"SS-{uuid.uuid4().hex[:16].upper()}"


class Floor(Base):
    """A building floor inside the Learning Resource Centre."""

    __tablename__ = "floors"

    id: Mapped[int] = mapped_column(Integer, primary_key=True, index=True)
    floor_number: Mapped[int] = mapped_column(Integer, unique=True, nullable=False)
    name: Mapped[str] = mapped_column(String(100), unique=True, nullable=False)
    description: Mapped[str | None] = mapped_column(String(255), nullable=True)
    is_sample_data: Mapped[bool] = mapped_column(Boolean, default=True, nullable=False)

    rooms: Mapped[list["Room"]] = relationship(
        back_populates="floor",
        cascade="all, delete-orphan",
        order_by="Room.id",
    )


class Room(Base):
    """A reading room or study zone located on a floor."""

    __tablename__ = "rooms"

    id: Mapped[int] = mapped_column(Integer, primary_key=True, index=True)
    floor_id: Mapped[int] = mapped_column(
        ForeignKey("floors.id", ondelete="CASCADE"),
        nullable=False,
        index=True,
    )
    room_code: Mapped[str] = mapped_column(String(32), unique=True, nullable=False)
    name: Mapped[str] = mapped_column(String(120), nullable=False)
    description: Mapped[str | None] = mapped_column(String(255), nullable=True)
    is_active: Mapped[bool] = mapped_column(Boolean, default=True, nullable=False)
    is_sample_data: Mapped[bool] = mapped_column(Boolean, default=True, nullable=False)

    floor: Mapped["Floor"] = relationship(back_populates="rooms")
    tables: Mapped[list["StudyTable"]] = relationship(
        back_populates="room",
        cascade="all, delete-orphan",
        order_by="StudyTable.id",
    )
    seats: Mapped[list["Seat"]] = relationship(
        back_populates="room",
        cascade="all, delete-orphan",
        order_by="Seat.id",
    )


class StudyTable(Base):
    """A physical study table inside a reading room (4, 6, or 8 seats)."""

    __tablename__ = "tables"
    __table_args__ = (
        CheckConstraint("capacity IN (4, 6, 8)", name="ck_tables_capacity_4_6_8"),
        UniqueConstraint("room_id", "table_code", name="uq_room_table_code"),
    )

    id: Mapped[int] = mapped_column(Integer, primary_key=True, index=True)
    room_id: Mapped[int] = mapped_column(
        ForeignKey("rooms.id", ondelete="CASCADE"),
        nullable=False,
        index=True,
    )
    table_code: Mapped[str] = mapped_column(String(32), nullable=False)
    label: Mapped[str] = mapped_column(String(64), nullable=False)
    capacity: Mapped[int] = mapped_column(Integer, nullable=False)
    pos_x: Mapped[float] = mapped_column(Float, default=0.0, nullable=False)
    pos_y: Mapped[float] = mapped_column(Float, default=0.0, nullable=False)
    width: Mapped[float] = mapped_column(Float, default=140.0, nullable=False)
    height: Mapped[float] = mapped_column(Float, default=90.0, nullable=False)
    is_sample_data: Mapped[bool] = mapped_column(Boolean, default=True, nullable=False)

    room: Mapped["Room"] = relationship(back_populates="tables")
    seats: Mapped[list["Seat"]] = relationship(
        back_populates="table",
        cascade="all, delete-orphan",
        order_by="Seat.seat_number",
    )


class Seat(Base):
    """An individual seat belonging to a table and a room."""

    __tablename__ = "seats"
    __table_args__ = (
        CheckConstraint(
            "status IN ('available', 'occupied', 'reserved', 'maintenance')",
            name="ck_seats_valid_status",
        ),
        UniqueConstraint("table_id", "seat_number", name="uq_table_seat_number"),
    )

    id: Mapped[int] = mapped_column(Integer, primary_key=True, index=True)
    table_id: Mapped[int] = mapped_column(
        ForeignKey("tables.id", ondelete="CASCADE"),
        nullable=False,
        index=True,
    )
    room_id: Mapped[int] = mapped_column(
        ForeignKey("rooms.id", ondelete="CASCADE"),
        nullable=False,
        index=True,
    )
    seat_code: Mapped[str] = mapped_column(String(64), unique=True, nullable=False, index=True)
    seat_number: Mapped[int] = mapped_column(Integer, nullable=False)
    pos_x: Mapped[float] = mapped_column(Float, default=0.0, nullable=False)
    pos_y: Mapped[float] = mapped_column(Float, default=0.0, nullable=False)
    qr_token: Mapped[str] = mapped_column(
        String(64),
        unique=True,
        nullable=False,
        default=generate_qr_token,
        index=True,
    )
    status: Mapped[str] = mapped_column(String(20), default="available", nullable=False)
    last_verified_at: Mapped[datetime | None] = mapped_column(UTCDateTime, nullable=True)
    is_sample_data: Mapped[bool] = mapped_column(Boolean, default=True, nullable=False)

    table: Mapped["StudyTable"] = relationship(back_populates="seats")
    room: Mapped["Room"] = relationship(back_populates="seats")
    sessions: Mapped[list["SeatSession"]] = relationship(
        back_populates="seat",
        cascade="all, delete-orphan",
        order_by="SeatSession.checked_in_at.desc()",
    )


class Student(Base):
    """Minimal student identity for prototype authentication."""

    __tablename__ = "students"

    id: Mapped[int] = mapped_column(Integer, primary_key=True, index=True)
    roll_number: Mapped[str] = mapped_column(String(32), unique=True, nullable=False, index=True)
    display_name: Mapped[str] = mapped_column(String(100), nullable=False)
    password_hash: Mapped[str] = mapped_column(String(255), nullable=False)
    created_at: Mapped[datetime] = mapped_column(UTCDateTime, default=utc_now, nullable=False)

    sessions: Mapped[list["SeatSession"]] = relationship(
        back_populates="student",
        cascade="all, delete-orphan",
    )


class SeatSession(Base):
    """A seat occupancy session created on QR check-in and tracked until release."""

    __tablename__ = "seat_sessions"
    __table_args__ = (
        CheckConstraint(
            "status IN ('active', 'completed', 'expired')",
            name="ck_seat_sessions_valid_status",
        ),
        Index(
            "uq_active_session_per_seat",
            "seat_id",
            unique=True,
            sqlite_where=text("status = 'active'"),
        ),
        Index(
            "uq_active_session_per_student",
            "student_id",
            unique=True,
            sqlite_where=text("status = 'active'"),
        ),
    )

    id: Mapped[int] = mapped_column(Integer, primary_key=True, index=True)
    seat_id: Mapped[int] = mapped_column(
        ForeignKey("seats.id", ondelete="CASCADE"),
        nullable=False,
        index=True,
    )
    student_id: Mapped[int] = mapped_column(
        ForeignKey("students.id", ondelete="CASCADE"),
        nullable=False,
        index=True,
    )
    status: Mapped[str] = mapped_column(String(20), default="active", nullable=False, index=True)
    checked_in_at: Mapped[datetime] = mapped_column(UTCDateTime, default=utc_now, nullable=False)
    last_confirmed_at: Mapped[datetime] = mapped_column(UTCDateTime, default=utc_now, nullable=False)
    expires_at: Mapped[datetime] = mapped_column(UTCDateTime, nullable=False, index=True)
    checked_out_at: Mapped[datetime | None] = mapped_column(UTCDateTime, nullable=True)

    seat: Mapped["Seat"] = relationship(back_populates="sessions")
    student: Mapped["Student"] = relationship(back_populates="sessions")
