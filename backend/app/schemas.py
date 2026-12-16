"""Pydantic request and response schemas for SeatSense APIs."""

from datetime import datetime
from typing import Literal

from pydantic import BaseModel, ConfigDict, Field, field_validator, model_validator

SeatStatusType = Literal["available", "occupied", "reserved", "maintenance"]
TableCapacityType = Literal[4, 6, 8]


class SeatSummary(BaseModel):
    """Public seat representation (excludes private student identity)."""

    model_config = ConfigDict(from_attributes=True)

    id: int
    table_id: int
    room_id: int
    seat_code: str
    seat_number: int
    pos_x: float
    pos_y: float
    status: SeatStatusType
    last_verified_at: datetime | None = None
    is_sample_data: bool


class SeatDetailResponse(SeatSummary):
    """Detailed seat view including table, room, and floor context."""

    table_code: str
    table_label: str
    room_code: str
    room_name: str
    floor_id: int
    floor_number: int
    floor_name: str


class SeatAvailabilityResponse(BaseModel):
    """Live availability payload for a single seat."""

    seat_id: int
    seat_code: str
    status: SeatStatusType
    is_available: bool
    last_verified_at: datetime | None = None
    active_session_expires_at: datetime | None = None


class SeatUpdateRequest(BaseModel):
    """Editable fields for an individual seat."""

    seat_code: str | None = Field(default=None, min_length=2, max_length=64)
    pos_x: float | None = None
    pos_y: float | None = None
    status: SeatStatusType | None = None


class TableOccupancySummary(BaseModel):
    """Capacity and live occupancy summary for a study table."""

    table_id: int
    room_id: int
    table_code: str
    label: str
    capacity: TableCapacityType
    pos_x: float
    pos_y: float
    width: float
    height: float
    total_seats: int
    available_seats: int
    occupied_seats: int
    reserved_seats: int
    maintenance_seats: int
    occupancy_rate: float
    is_sample_data: bool


class TableWithSeatsResponse(TableOccupancySummary):
    """Table summary together with all child seats."""

    seats: list[SeatSummary]


class LayoutSeatConfig(BaseModel):
    """Configurable coordinate and identity definition for a single seat."""

    seat_number: int = Field(ge=1)
    seat_code: str | None = Field(default=None, min_length=2, max_length=64)
    pos_x: float
    pos_y: float
    status: SeatStatusType = "available"


class TableCreateRequest(BaseModel):
    """Request payload to create a new study table with auto-generated or custom seats."""

    table_code: str = Field(min_length=2, max_length=32)
    label: str = Field(min_length=2, max_length=64)
    capacity: TableCapacityType
    pos_x: float = 0.0
    pos_y: float = 0.0
    width: float = 140.0
    height: float = 90.0
    seat_prefix: str | None = Field(default=None, min_length=2, max_length=40)
    seats: list[LayoutSeatConfig] | None = None

    @model_validator(mode="after")
    def validate_custom_seats(self) -> "TableCreateRequest":
        if self.seats is not None:
            if len(self.seats) != self.capacity:
                raise ValueError(
                    f"Custom seats count ({len(self.seats)}) must match table capacity ({self.capacity})."
                )
            numbers = [seat.seat_number for seat in self.seats]
            if len(set(numbers)) != len(numbers):
                raise ValueError("Duplicate seat_number values in custom seats.")
        return self


class TableUpdateRequest(BaseModel):
    """Editable fields for an existing table."""

    label: str | None = Field(default=None, min_length=2, max_length=64)
    pos_x: float | None = None
    pos_y: float | None = None
    width: float | None = None
    height: float | None = None


class RoomOccupancySummary(BaseModel):
    """Room-wise live availability and occupancy summary."""

    room_id: int
    floor_id: int
    floor_number: int
    floor_name: str
    room_code: str
    name: str
    description: str | None = None
    is_active: bool
    is_sample_data: bool
    total_tables: int
    total_seats: int
    available_seats: int
    occupied_seats: int
    reserved_seats: int
    maintenance_seats: int
    occupancy_rate: float


class RoomTablesResponse(BaseModel):
    """Room metadata plus all tables and seats in the room."""

    room: RoomOccupancySummary
    tables: list[TableWithSeatsResponse]


class RoomCreateRequest(BaseModel):
    """Request payload to add a new reading room to a floor."""

    room_code: str = Field(min_length=2, max_length=32)
    name: str = Field(min_length=2, max_length=120)
    description: str | None = Field(default=None, max_length=255)
    is_active: bool = True
    is_sample_data: bool | None = None


class RoomUpdateRequest(BaseModel):
    """Editable fields for a reading room."""

    name: str | None = Field(default=None, min_length=2, max_length=120)
    description: str | None = Field(default=None, max_length=255)
    is_active: bool | None = None


class FloorCreateRequest(BaseModel):
    """Request payload to add a new floor to the LRC layout."""

    floor_number: int
    name: str = Field(min_length=2, max_length=100)
    description: str | None = Field(default=None, max_length=255)
    is_sample_data: bool = True


class FloorUpdateRequest(BaseModel):
    """Editable fields for an existing floor."""

    floor_number: int | None = None
    name: str | None = Field(default=None, min_length=2, max_length=100)
    description: str | None = Field(default=None, max_length=255)
    is_sample_data: bool | None = None


class FloorResponse(BaseModel):
    """Floor metadata with aggregate room and seat counts."""

    id: int
    floor_number: int
    name: str
    description: str | None = None
    is_sample_data: bool
    total_rooms: int
    total_seats: int
    available_seats: int
    occupied_seats: int


class OverallOccupancySummary(BaseModel):
    """Building-wide live availability and room-wise breakdown."""

    total_floors: int
    total_rooms: int
    total_tables: int
    total_seats: int
    available_seats: int
    occupied_seats: int
    reserved_seats: int
    maintenance_seats: int
    occupancy_rate: float
    is_sample_layout: bool
    data_notice: str
    rooms: list[RoomOccupancySummary]


class LayoutTableConfig(TableCreateRequest):
    """Configurable table entry inside a layout configuration file or API payload."""


class LayoutRoomConfig(BaseModel):
    """Configurable room entry inside a layout configuration file or API payload."""

    room_code: str = Field(min_length=2, max_length=32)
    name: str = Field(min_length=2, max_length=120)
    description: str | None = Field(default=None, max_length=255)
    is_active: bool = True
    tables: list[LayoutTableConfig] = Field(default_factory=list)


class LayoutFloorConfig(BaseModel):
    """Configurable floor entry inside a layout configuration file or API payload."""

    floor_number: int
    name: str = Field(min_length=2, max_length=100)
    description: str | None = Field(default=None, max_length=255)
    rooms: list[LayoutRoomConfig] = Field(default_factory=list)


class LayoutConfigPayload(BaseModel):
    """Full configurable LRC layout payload for file seeding, export, and import."""

    layout_name: str = Field(default="Configured LRC Layout", min_length=2, max_length=120)
    version: str = Field(default="1.0", min_length=1, max_length=32)
    is_sample_data: bool = True
    disclaimer: str | None = Field(default=None, max_length=500)
    floors: list[LayoutFloorConfig] = Field(min_length=1)

    @model_validator(mode="after")
    def validate_unique_identifiers(self) -> "LayoutConfigPayload":
        floor_numbers: set[int] = set()
        floor_names: set[str] = set()
        room_codes: set[str] = set()
        seat_codes: set[str] = set()

        for floor in self.floors:
            if floor.floor_number in floor_numbers:
                raise ValueError(f"Duplicate floor_number: {floor.floor_number}.")
            floor_numbers.add(floor.floor_number)
            if floor.name.strip() in floor_names:
                raise ValueError(f"Duplicate floor name: {floor.name}.")
            floor_names.add(floor.name.strip())

            for room in floor.rooms:
                rc = room.room_code.strip()
                if rc in room_codes:
                    raise ValueError(f"Duplicate room_code: {rc}.")
                room_codes.add(rc)

                table_codes: set[str] = set()
                for table in room.tables:
                    tc = table.table_code.strip()
                    if tc in table_codes:
                        raise ValueError(f"Duplicate table_code {tc} in room {rc}.")
                    table_codes.add(tc)

                    prefix = (table.seat_prefix or f"{rc}-{tc}").strip()
                    if table.seats is not None:
                        for seat in table.seats:
                            sc = (seat.seat_code or f"{prefix}-S{seat.seat_number}").strip()
                            if sc in seat_codes:
                                raise ValueError(f"Duplicate seat_code: {sc}.")
                            seat_codes.add(sc)
                    else:
                        for seat_num in range(1, table.capacity + 1):
                            sc = f"{prefix}-S{seat_num}"
                            if sc in seat_codes:
                                raise ValueError(f"Duplicate seat_code: {sc}.")
                            seat_codes.add(sc)

        return self


class LayoutImportResponse(BaseModel):
    """Result summary returned after importing or replacing the LRC layout."""

    layout_name: str
    replaced: bool
    is_sample_data: bool
    floors_created: int
    rooms_created: int
    tables_created: int
    seats_created: int
    message: str


class StudentRegisterRequest(BaseModel):
    """Registration payload for prototype student accounts."""

    roll_number: str = Field(min_length=4, max_length=32)
    display_name: str = Field(min_length=2, max_length=100)
    password: str = Field(min_length=6, max_length=128)

    @field_validator("roll_number")
    @classmethod
    def normalize_roll_number(cls, value: str) -> str:
        cleaned = value.strip().upper()
        if not cleaned or " " in cleaned:
            raise ValueError("Roll number must not contain spaces.")
        return cleaned

    @field_validator("display_name")
    @classmethod
    def clean_display_name(cls, value: str) -> str:
        cleaned = value.strip()
        if len(cleaned) < 2:
            raise ValueError("Display name must be at least 2 characters.")
        return cleaned


class StudentLoginRequest(BaseModel):
    """Login payload for student accounts."""

    roll_number: str = Field(min_length=4, max_length=32)
    password: str = Field(min_length=1, max_length=128)

    @field_validator("roll_number")
    @classmethod
    def normalize_roll_number(cls, value: str) -> str:
        return value.strip().upper()


class StudentProfile(BaseModel):
    """Safe student profile (never includes password hash)."""

    model_config = ConfigDict(from_attributes=True)

    id: int
    roll_number: str
    display_name: str
    created_at: datetime


class AuthTokenResponse(BaseModel):
    """Authentication response carrying bearer access token."""

    access_token: str
    token_type: str = "bearer"
    student: StudentProfile


# --- Milestone 2: QR & Session Lifecycle Schemas ---


class QRSeatInfo(BaseModel):
    """Metadata and download links for a seat's stable QR code."""

    seat_id: int
    seat_code: str
    room_id: int
    room_code: str
    table_id: int
    table_code: str
    qr_token: str
    scan_url: str
    image_svg_url: str
    image_png_url: str


class QRGenerateResponse(BaseModel):
    """Result of ensuring QR codes exist for all configured seats."""

    total_seats: int
    tokens_created: int
    seats: list[QRSeatInfo]


class QRLookupResponse(BaseModel):
    """Seat details and live status resolved from a QR identifier."""

    seat_id: int
    seat_code: str
    seat_number: int
    qr_token: str
    status: SeatStatusType
    is_available: bool
    last_verified_at: datetime | None = None
    active_session_expires_at: datetime | None = None
    table_id: int
    table_code: str
    table_label: str
    table_capacity: TableCapacityType
    room_id: int
    room_code: str
    room_name: str
    floor_id: int
    floor_number: int
    floor_name: str
    is_sample_data: bool
    verification_note: str = (
        "QR scan identifies the seat; occupancy depends on check-in and 2-hour reconfirmation."
    )


class SessionCheckInRequest(BaseModel):
    """Payload for checking into a seat via its QR token or scan URL."""

    qr_token: str = Field(min_length=4, max_length=512)


class SessionReconfirmRequest(BaseModel):
    """Optional payload when reconfirming an active seat session."""

    qr_token: str | None = Field(default=None, min_length=4, max_length=512)


class SeatSessionResponse(BaseModel):
    """Seat occupancy session details returned to the owning student."""

    id: int
    seat_id: int
    seat_code: str
    table_id: int
    table_code: str
    room_id: int
    room_code: str
    room_name: str
    floor_number: int
    floor_name: str
    status: Literal["active", "completed", "expired"]
    checked_in_at: datetime
    last_confirmed_at: datetime
    expires_at: datetime
    checked_out_at: datetime | None = None
    remaining_seconds: int


class ActiveSessionResponse(BaseModel):
    """Wrapper for retrieving a student's current active session (if any)."""

    has_active_session: bool
    session: SeatSessionResponse | None = None
