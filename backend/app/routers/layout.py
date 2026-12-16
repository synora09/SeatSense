"""Configurable layout export and import/replacement endpoints."""

from fastapi import APIRouter, Depends, Query
from sqlalchemy.orm import Session

from app.database import get_db
from app.schemas import LayoutConfigPayload, LayoutImportResponse
from app.services import layout as layout_service

router = APIRouter(prefix="/api/layout", tags=["Layout Configuration"])


@router.get("", response_model=LayoutConfigPayload)
def export_layout(db: Session = Depends(get_db)) -> LayoutConfigPayload:
    """Export the current LRC layout (floors, rooms, tables, seat coordinates)."""
    return layout_service.export_layout_config(db)


@router.put("", response_model=LayoutImportResponse)
def import_or_replace_layout(
    payload: LayoutConfigPayload,
    replace: bool = Query(
        default=True,
        description="Replace the entire existing layout (true) or merge new items (false).",
    ),
    force: bool = Query(
        default=False,
        description="Allow replacing even when active seat sessions exist.",
    ),
    db: Session = Depends(get_db),
) -> LayoutImportResponse:
    """Import or replace the LRC layout from JSON without changing the database schema."""
    return layout_service.import_layout_config(
        db,
        payload,
        replace=replace,
        force=force,
    )
