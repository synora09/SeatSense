"""QR generation, lookup, and downloadable image endpoints."""

from fastapi import APIRouter, Depends, Query
from fastapi.responses import Response
from sqlalchemy.orm import Session

from app.database import get_db
from app.schemas import QRGenerateResponse, QRLookupResponse
from app.services import qr as qr_service
from app.services.clock import ClockFn, get_clock
from app.services.sessions import expire_if_any_stale

router = APIRouter(prefix="/api/qr", tags=["QR Codes"])


@router.post("/generate", response_model=QRGenerateResponse)
@router.get("/seats", response_model=QRGenerateResponse)
def generate_or_list_seat_qr_codes(
    db: Session = Depends(get_db),
) -> QRGenerateResponse:
    """Ensure every configured seat has a stable QR token and return all QR metadata."""
    return qr_service.ensure_all_seat_qr_tokens(db)


@router.get("/lookup", response_model=QRLookupResponse)
def lookup_seat_by_qr_query(
    token: str = Query(min_length=4, max_length=512),
    db: Session = Depends(get_db),
    clock: ClockFn = Depends(get_clock),
) -> QRLookupResponse:
    """Look up seat details and availability using a QR token or scan URL query."""
    expire_if_any_stale(db, now=clock())
    return qr_service.lookup_seat_by_qr(db, token)


@router.get("/lookup/{qr_token}", response_model=QRLookupResponse)
def lookup_seat_by_qr_path(
    qr_token: str,
    db: Session = Depends(get_db),
    clock: ClockFn = Depends(get_clock),
) -> QRLookupResponse:
    """Look up seat details and availability using a QR token in the path."""
    expire_if_any_stale(db, now=clock())
    return qr_service.lookup_seat_by_qr(db, qr_token)


@router.get("/seats/{seat_id}/image")
def download_seat_qr_image(
    seat_id: int,
    format: qr_service.QRImageFormat = Query(default="png"),
    db: Session = Depends(get_db),
) -> Response:
    """Download a QR code image (PNG or SVG) for a single seat."""
    payload, media_type, filename = qr_service.render_seat_qr_image(
        db,
        seat_id=seat_id,
        image_format=format,
    )
    return Response(
        content=payload,
        media_type=media_type,
        headers={"Content-Disposition": f'inline; filename="{filename}"'},
    )


@router.get("/download-all")
def download_all_seat_qr_codes(
    format: qr_service.QRImageFormat = Query(default="png"),
    db: Session = Depends(get_db),
) -> Response:
    """Download a ZIP archive containing QR images for every configured seat."""
    archive_bytes = qr_service.build_all_seats_qr_zip(db, image_format=format)
    return Response(
        content=archive_bytes,
        media_type="application/zip",
        headers={"Content-Disposition": f'attachment; filename="seatsense-qr-{format}.zip"'},
    )
