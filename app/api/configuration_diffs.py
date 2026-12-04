"""Read-only comparison metadata; never decrypt archives from HTTP."""
from typing import Literal
from uuid import UUID

from fastapi import APIRouter, Depends, HTTPException, Query, Response
from sqlalchemy import select, func
from sqlalchemy.orm import Session

from app.config import settings
from app.database import get_db
from app.models.configuration_diff import ConfigurationDiffRecord as Record
from app.services.routeros.configuration_snapshot import RESOURCE_NAMES

router = APIRouter(prefix="/api/configuration-diffs", tags=["Configuration Changes"])
Status = Literal["baseline", "changed", "unchanged", "incompatible", "error"]
STATUSES = ("baseline", "changed", "unchanged", "incompatible", "error")
KINDS = ("added", "removed", "modified")


def protect(response):
    if not settings.api_auth_enabled:
        raise HTTPException(403, "Configuration diff API requires authentication")
    response.headers["Cache-Control"] = "no-store"


def view(row):
    counts = {resource: {kind: getattr(row, resource + "_" + kind) for kind in KINDS}
              for resource in RESOURCE_NAMES}
    comparable = row.status in ("changed", "unchanged")
    return {"current_archive_uid": row.current_archive_uid,
            "previous_archive_uid": row.previous_archive_uid,
            "device_uid": row.device_uid, "evaluated_at": row.evaluated_at,
            "status": row.status, "error_code": row.error_code,
            "counts": counts if comparable else None,
            "totals": {kind: sum(c[kind] for c in counts.values()) for kind in KINDS}
                      if comparable else None}


@router.get("")
def history(response: Response, device_uid: UUID | None = None,
            status: Status | None = None,
            limit: int = Query(50, ge=1, le=200),
            offset: int = Query(0, ge=0, le=1000000), db: Session = Depends(get_db)):
    protect(response)
    stmt = select(Record)
    if device_uid is not None:
        stmt = stmt.where(Record.device_uid == device_uid)
    if status is not None:
        stmt = stmt.where(Record.status == status)
    total = db.scalar(select(func.count()).select_from(stmt.subquery())) or 0
    rows = db.scalars(stmt.order_by(Record.evaluated_at.desc(), Record.current_archive_uid.desc())
                      .offset(offset).limit(limit))
    return {"total": total, "limit": limit, "offset": offset, "comparisons": [view(r) for r in rows]}


@router.get("/summary")
def summary(response: Response, device_uid: UUID | None = None, db: Session = Depends(get_db)):
    protect(response)
    stmt = select(Record.status, func.count()).group_by(Record.status)
    if device_uid is not None:
        stmt = stmt.where(Record.device_uid == device_uid)
    counts = dict(db.execute(stmt).all())
    statuses = {status: counts.get(status, 0) for status in STATUSES}
    return {"total": sum(statuses.values()), "statuses": statuses,
            "evaluation_enabled": settings.configuration_drift_enabled}


@router.get("/{current_archive_uid}")
def detail(current_archive_uid: UUID, response: Response, db: Session = Depends(get_db)):
    protect(response)
    row = db.get(Record, current_archive_uid)
    if row is None:
        raise HTTPException(404, "Configuration comparison not found")
    return view(row)
