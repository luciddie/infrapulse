"""Metadata-only configuration archive API; no access to encrypted blobs or keys."""
from typing import Literal
from uuid import UUID

from fastapi import APIRouter, Depends, HTTPException, Query, Response
from sqlalchemy import select, func
from sqlalchemy.orm import Session

from app.database import get_db
from app.models.configuration_backup import ConfigurationArchive as Archive
from app.models.configuration_backup import ConfigurationBackupAttempt as Attempt
from app.config import settings

router = APIRouter(prefix="/api/configuration-backups", tags=["Configuration Backups"])

ARCHIVE_FIELDS = (
    Archive.archive_uid, Archive.attempt_id, Archive.device_uid, Archive.expected_ip,
    Archive.schema_version, Archive.started_at, Archive.finished_at, Archive.payload_size,
)
ATTEMPT_FIELDS = (
    Attempt.id.label("attempt_id"), Attempt.device_uid, Attempt.expected_ip,
    Attempt.started_at, Attempt.finished_at, Attempt.outcome, Attempt.error_code,
)


def protect(response):
    # Infrastructure metadata is confidential even without archive contents.
    if not settings.api_auth_enabled:
        raise HTTPException(403, "Configuration backup API requires authentication")
    response.headers["Cache-Control"] = "no-store"


@router.get("/archives")
def archives(response: Response, device_uid: UUID | None = None,
             limit: int = Query(50, ge=1, le=200),
             offset: int = Query(0, ge=0, le=1000000), db: Session = Depends(get_db)):
    protect(response)
    stmt = select(*ARCHIVE_FIELDS)
    if device_uid is not None:
        stmt = stmt.where(Archive.device_uid == device_uid)
    total = db.scalar(select(func.count()).select_from(stmt.subquery())) or 0
    rows = db.execute(stmt.order_by(Archive.started_at.desc(), Archive.archive_uid.desc())
                      .offset(offset).limit(limit)).mappings().all()
    return {"total": total, "limit": limit, "offset": offset, "archives": [dict(row) for row in rows]}


@router.get("/attempts")
def attempts(response: Response, device_uid: UUID | None = None,
             outcome: Literal["running", "success", "error"] | None = None,
             limit: int = Query(50, ge=1, le=200),
             offset: int = Query(0, ge=0, le=1000000), db: Session = Depends(get_db)):
    protect(response)
    stmt = select(*ATTEMPT_FIELDS)
    if device_uid is not None:
        stmt = stmt.where(Attempt.device_uid == device_uid)
    if outcome is not None:
        stmt = stmt.where(Attempt.outcome == outcome)
    total = db.scalar(select(func.count()).select_from(stmt.subquery())) or 0
    rows = db.execute(stmt.order_by(Attempt.started_at.desc(), Attempt.id.desc())
                      .offset(offset).limit(limit)).mappings().all()
    return {"total": total, "limit": limit, "offset": offset, "attempts": [dict(row) for row in rows]}


@router.get("/summary")
def summary(response: Response, device_uid: UUID | None = None,
            db: Session = Depends(get_db)):
    protect(response)
    archive_stmt = select(func.count(), func.coalesce(func.sum(Archive.payload_size), 0),
                          func.max(Archive.finished_at), func.count(func.distinct(Archive.device_uid))).select_from(Archive)
    attempt_stmt = select(Attempt.outcome, func.count()).group_by(Attempt.outcome)
    if device_uid is not None:
        archive_stmt = archive_stmt.where(Archive.device_uid == device_uid)
        attempt_stmt = attempt_stmt.where(Attempt.device_uid == device_uid)
    total, size, last, devices = db.execute(archive_stmt).one()
    counts = dict(db.execute(attempt_stmt).all())
    return {"total_archives": total, "payload_bytes": size, "last_archive_at": last,
            "archived_devices": devices, "successful_attempts": counts.get("success", 0),
            "failed_attempts": counts.get("error", 0), "running_attempts": counts.get("running", 0)}


@router.get("/archives/{archive_uid}")
def detail(archive_uid: UUID, response: Response, db: Session = Depends(get_db)):
    protect(response)
    row = db.execute(select(*ARCHIVE_FIELDS).where(
        Archive.archive_uid == archive_uid)).mappings().one_or_none()
    if row is None:
        raise HTTPException(404, "Configuration archive not found")
    return dict(row)
