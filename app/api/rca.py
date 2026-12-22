"""Phase 3A Root Cause Analysis REST API."""

from __future__ import annotations

from fastapi import APIRouter, Depends, Query, Request
from pydantic import BaseModel
from sqlalchemy.orm import Session

from app.database import get_db
from app.security import ensure_site_access, get_allowed_site_ids
from app.services.rca_engine import analyze_root_causes

router = APIRouter(prefix="/api/rca", tags=["Root Cause Analysis"])


class RcaAnalyzeRequest(BaseModel):
    site_id: int | None = None
    hours: int = 24
    include_stale: bool = False
    emit_events: bool = True


@router.get("/analysis")
def get_rca_analysis(
    request: Request,
    site_id: int | None = Query(default=None, ge=1),
    hours: int = Query(default=24, ge=1, le=168),
    include_stale: bool = Query(default=False),
    db: Session = Depends(get_db),
):
    allowed = get_allowed_site_ids(request, db)
    if site_id is not None:
        ensure_site_access(request, db, site_id)
    return analyze_root_causes(
        db,
        site_id=site_id,
        allowed_site_ids=allowed,
        hours=hours,
        include_stale=include_stale,
        emit_events=False,
    )


@router.post("/analyze")
def run_rca_analysis(
    payload: RcaAnalyzeRequest,
    request: Request,
    db: Session = Depends(get_db),
):
    allowed = get_allowed_site_ids(request, db)
    if payload.site_id is not None:
        ensure_site_access(request, db, payload.site_id)
    return analyze_root_causes(
        db,
        site_id=payload.site_id,
        allowed_site_ids=allowed,
        hours=max(1, min(payload.hours, 168)),
        include_stale=payload.include_stale,
        emit_events=payload.emit_events,
    )
