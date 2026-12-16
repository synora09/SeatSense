"""Table endpoints."""

from fastapi import APIRouter, Depends, Query, Response, status
from sqlalchemy.orm import Session

from app.database import get_db
from app.schemas import TableUpdateRequest, TableWithSeatsResponse
from app.services import layout as layout_service
from app.services.clock import ClockFn, get_clock
from app.services.sessions import expire_if_any_stale

router = APIRouter(prefix="/api/tables", tags=["Tables"])


@router.get("/{table_id}", response_model=TableWithSeatsResponse)
def get_table(
    table_id: int,
    db: Session = Depends(get_db),
    clock: ClockFn = Depends(get_clock),
) -> TableWithSeatsResponse:
    """Retrieve table details, capacity, seats, and occupancy."""
    expire_if_any_stale(db, now=clock())
    return layout_service.get_table_occupancy(db, table_id)


@router.get("/{table_id}/occupancy", response_model=TableWithSeatsResponse)
def get_table_occupancy(
    table_id: int,
    db: Session = Depends(get_db),
    clock: ClockFn = Depends(get_clock),
) -> TableWithSeatsResponse:
    """Retrieve live table capacity and occupancy."""
    expire_if_any_stale(db, now=clock())
    return layout_service.get_table_occupancy(db, table_id)


@router.patch("/{table_id}", response_model=TableWithSeatsResponse)
def patch_table(
    table_id: int,
    payload: TableUpdateRequest,
    db: Session = Depends(get_db),
) -> TableWithSeatsResponse:
    """Update editable table label or map coordinates."""
    return layout_service.update_table(db, table_id, payload)


@router.delete("/{table_id}", status_code=status.HTTP_204_NO_CONTENT)
def delete_table(
    table_id: int,
    force: bool = Query(default=False),
    db: Session = Depends(get_db),
) -> Response:
    """Delete a study table and its seats."""
    layout_service.delete_table(db, table_id, force=force)
    return Response(status_code=status.HTTP_204_NO_CONTENT)
