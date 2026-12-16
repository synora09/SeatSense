"""QR token generation, lookup, and downloadable Segno image rendering."""

import io
import json
from typing import Literal
from urllib.parse import parse_qs, urlparse
import zipfile

from fastapi import HTTPException, status
import segno
from sqlalchemy import select
from sqlalchemy.orm import Session, selectinload

from app.config import get_settings
from app.models import Room, Seat, SeatSession, generate_qr_token
from app.schemas import QRGenerateResponse, QRLookupResponse, QRSeatInfo

QRImageFormat = Literal["svg", "png"]


def extract_qr_token(raw_value: str) -> str:
    """Extract a normalized qr_token from either a raw token or full scan URL."""
    cleaned = raw_value.strip()
    if not cleaned:
        return ""

    if cleaned.startswith(("http://", "https://")) or "token=" in cleaned:
        parsed = urlparse(cleaned)
        query_params = parse_qs(parsed.query)
        token_list = query_params.get("token")
        if token_list and token_list[0].strip():
            return token_list[0].strip().upper()
        if "token=" in cleaned and not parsed.query:
            return cleaned.split("token=", 1)[1].split("&", 1)[0].strip().upper()

    return cleaned.upper()


def build_scan_url(qr_token: str) -> str:
    """Build the frontend scan URL embedded inside a seat's QR code."""
    settings = get_settings()
    return f"{settings.qr_base_url}?token={qr_token}"


def _to_qr_seat_info(seat: Seat) -> QRSeatInfo:
    return QRSeatInfo(
        seat_id=seat.id,
        seat_code=seat.seat_code,
        room_id=seat.room_id,
        room_code=seat.room.room_code,
        table_id=seat.table_id,
        table_code=seat.table.table_code,
        qr_token=seat.qr_token,
        scan_url=build_scan_url(seat.qr_token),
        image_svg_url=f"/api/qr/seats/{seat.id}/image?format=svg",
        image_png_url=f"/api/qr/seats/{seat.id}/image?format=png",
    )


def ensure_all_seat_qr_tokens(db: Session) -> QRGenerateResponse:
    """Ensure every configured seat has a stable QR token without changing existing ones."""
    seats = db.scalars(
        select(Seat)
        .options(selectinload(Seat.room), selectinload(Seat.table))
        .order_by(Seat.id)
    ).all()

    created = 0
    for seat in seats:
        if not seat.qr_token:
            seat.qr_token = generate_qr_token()
            created += 1

    if created > 0:
        db.commit()

    return QRGenerateResponse(
        total_seats=len(seats),
        tokens_created=created,
        seats=[_to_qr_seat_info(seat) for seat in seats],
    )


def lookup_seat_by_qr(db: Session, raw_qr_input: str) -> QRLookupResponse:
    """Look up public seat, table, and room metadata by QR identifier."""
    qr_token = extract_qr_token(raw_qr_input)
    if not qr_token:
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail="Invalid QR identifier.",
        )

    seat = db.scalar(
        select(Seat)
        .where(Seat.qr_token == qr_token)
        .options(
            selectinload(Seat.table),
            selectinload(Seat.room).selectinload(Room.floor),
        )
    )
    if seat is None:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail="Invalid QR code: seat not found.",
        )

    active_expires = None
    if seat.status == "occupied":
        active_session = db.scalar(
            select(SeatSession).where(
                SeatSession.seat_id == seat.id,
                SeatSession.status == "active",
            )
        )
        if active_session is not None:
            active_expires = active_session.expires_at

    return QRLookupResponse(
        seat_id=seat.id,
        seat_code=seat.seat_code,
        seat_number=seat.seat_number,
        qr_token=seat.qr_token,
        status=seat.status,  # type: ignore[arg-type]
        is_available=seat.status == "available",
        last_verified_at=seat.last_verified_at,
        active_session_expires_at=active_expires,
        table_id=seat.table_id,
        table_code=seat.table.table_code,
        table_label=seat.table.label,
        table_capacity=seat.table.capacity,  # type: ignore[arg-type]
        room_id=seat.room_id,
        room_code=seat.room.room_code,
        room_name=seat.room.name,
        floor_id=seat.room.floor.id,
        floor_number=seat.room.floor.floor_number,
        floor_name=seat.room.floor.name,
        is_sample_data=seat.is_sample_data,
    )


def render_seat_qr_image(
    db: Session,
    seat_id: int,
    image_format: QRImageFormat = "png",
) -> tuple[bytes, str, str]:
    """Render a downloadable QR code image (PNG or SVG) for a single seat."""
    seat = db.scalar(select(Seat).where(Seat.id == seat_id))
    if seat is None:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail=f"Seat {seat_id} not found.",
        )

    qr = segno.make(build_scan_url(seat.qr_token), error="m")
    buffer = io.BytesIO()
    if image_format == "svg":
        qr.save(buffer, kind="svg", scale=6, xmldecl=False)
        media_type = "image/svg+xml"
        filename = f"{seat.seat_code}.svg"
    else:
        qr.save(buffer, kind="png", scale=8, border=2)
        media_type = "image/png"
        filename = f"{seat.seat_code}.png"

    return buffer.getvalue(), media_type, filename


def build_all_seats_qr_zip(
    db: Session,
    image_format: QRImageFormat = "png",
) -> bytes:
    """Bundle downloadable QR images and a manifest for every configured seat."""
    seats = db.scalars(
        select(Seat)
        .options(selectinload(Seat.room), selectinload(Seat.table))
        .order_by(Seat.id)
    ).all()

    zip_buffer = io.BytesIO()
    manifest: list[dict[str, str | int]] = []

    with zipfile.ZipFile(zip_buffer, mode="w", compression=zipfile.ZIP_DEFLATED) as archive:
        for seat in seats:
            scan_url = build_scan_url(seat.qr_token)
            qr = segno.make(scan_url, error="m")
            img_buffer = io.BytesIO()
            if image_format == "svg":
                qr.save(img_buffer, kind="svg", scale=6, xmldecl=False)
                ext = "svg"
            else:
                qr.save(img_buffer, kind="png", scale=8, border=2)
                ext = "png"

            filename = f"{seat.room.room_code}/{seat.seat_code}.{ext}"
            archive.writestr(filename, img_buffer.getvalue())
            manifest.append(
                {
                    "seat_id": seat.id,
                    "seat_code": seat.seat_code,
                    "room_code": seat.room.room_code,
                    "table_code": seat.table.table_code,
                    "qr_token": seat.qr_token,
                    "scan_url": scan_url,
                    "file": filename,
                }
            )

        archive.writestr("qr_manifest.json", json.dumps(manifest, indent=2))

    return zip_buffer.getvalue()
