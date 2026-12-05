"""Authenticated operator API. No network actions or notification replay."""
from datetime import datetime, timezone
from typing import Literal
from uuid import UUID

from fastapi import APIRouter, Depends, HTTPException, Query, Response
from sqlalchemy import select, func, case, and_, text
from sqlalchemy.exc import SQLAlchemyError
from sqlalchemy.orm import Session

from app.config import settings
from app.database import get_db
from app.models.maintenance import MaintenanceWindow as Window, MaintenanceTarget as Target
from app.models.maintenance import MaintenanceSuppression as Suppression
from app.repositories.maintenance import create_window, cancel_window, MaintenanceError
from app.services.maintenance_windows import MaintenanceRequest, window_state, MAX_WINDOWS, MAX_PENDING, MAX_TARGETS
from app.services.maintenance_policy import MAX_SUPPRESSIONS

router = APIRouter(prefix="/api/maintenance", tags=["Maintenance"])
State = Literal["scheduled", "active", "ended", "cancelled"]
Kind = Literal["device", "service", "port_open", "port_resolved", "configuration_drift"]
STATES = ("scheduled", "active", "ended", "cancelled")


def protect(response, *, write=False):
    if not settings.api_auth_enabled:
        raise HTTPException(403, "Maintenance requires API authentication", headers={"Cache-Control": "no-store"})
    if write and not settings.maintenance_enabled:
        raise HTTPException(409, "Maintenance is disabled", headers={"Cache-Control": "no-store"})
    response.headers["Cache-Control"] = "no-store"


def limits(db):
    db.execute(text("SET LOCAL statement_timeout = 3000"))
    db.execute(text("SET LOCAL lock_timeout = 1000"))


def state_expression(now):
    return case(
        (and_(Window.cancelled_at.is_not(None), Window.cancelled_at <= now), "cancelled"),
        (Window.starts_at > now, "scheduled"),
        (Window.ends_at > now, "active"),
        else_="ended")


def scope(stmt, device_uid):
    if device_uid is not None:
        stmt = stmt.where(select(Target.window_uid).where(
            Target.window_uid == Window.window_uid, Target.device_uid == device_uid).exists())
    return stmt


def view(row, targets, now):
    state = window_state(row, now)
    effective_end = min(row.ends_at, row.cancelled_at) if row.cancelled_at else row.ends_at
    return {
        "window_uid": row.window_uid, "created_at": row.created_at,
        "starts_at": row.starts_at, "ends_at": row.ends_at, "cancelled_at": row.cancelled_at,
        "effective_ends_at": max(row.starts_at, effective_end),
        "reason": row.reason, "target_type": row.target_type,
        "source_group_id": row.source_group_id, "source_group_name": row.source_group_name,
        "state": state, "effective": settings.maintenance_enabled and state == "active",
        "target_count": len(targets), "device_uids": targets,
    }


def target_map(db, ids):
    result = {}
    if ids:
        for uid, device in db.execute(select(Target.window_uid, Target.device_uid)
                .where(Target.window_uid.in_(ids)).order_by(Target.window_uid, Target.device_uid)):
            result.setdefault(uid, []).append(device)
    return result


def error_response(exc):
    code = str(exc)
    status = {"target_not_found": 404, "window_not_found": 404,
              "invalid_interval": 422, "empty_group": 422, "target_limit": 422,
              "capacity": 409, "already_ended": 409}.get(code, 409)
    return HTTPException(status, code, headers={"Cache-Control": "no-store"})


@router.get("/windows")
def windows(response: Response, state: State | None = None, device_uid: UUID | None = None,
            limit: int = Query(20, ge=1, le=50), offset: int = Query(0, ge=0, le=1000000),
            db: Session = Depends(get_db)):
    protect(response)
    limits(db)
    now = datetime.now(timezone.utc)
    stmt = scope(select(Window), device_uid)
    if state is not None:
        stmt = stmt.where(state_expression(now) == state)
    total = db.scalar(select(func.count()).select_from(stmt.subquery())) or 0
    rows = list(db.scalars(stmt.order_by(Window.created_at.desc(), Window.window_uid.desc()).offset(offset).limit(limit)))
    targets = target_map(db, [r.window_uid for r in rows])
    return {"enabled": settings.maintenance_enabled, "server_time": now, "total": total,
            "limit": limit, "offset": offset,
            "windows": [view(r, targets.get(r.window_uid, []), now) for r in rows]}


@router.get("/summary")
def summary(response: Response, device_uid: UUID | None = None, db: Session = Depends(get_db)):
    protect(response)
    limits(db)
    now = datetime.now(timezone.utc)
    expr = state_expression(now)
    counts = dict(db.execute(scope(select(expr, func.count()).select_from(Window), device_uid)
                            .group_by(expr)).all())
    audit = select(func.count()).select_from(Suppression)
    if device_uid is not None:
        audit = audit.where(Suppression.device_uid == device_uid)
    return {"enabled": settings.maintenance_enabled, "server_time": now,
            "states": {s: counts.get(s, 0) for s in STATES},
            "suppression_count": db.scalar(audit) or 0,
            "limits": {"windows": MAX_WINDOWS, "pending_windows": MAX_PENDING,
                       "targets_per_window": MAX_TARGETS, "suppressions": MAX_SUPPRESSIONS}}


@router.get("/suppressions")
def suppressions(response: Response, device_uid: UUID | None = None,
                 window_uid: UUID | None = None, event_kind: Kind | None = None,
                 limit: int = Query(50, ge=1, le=200), offset: int = Query(0, ge=0, le=1000000),
                 db: Session = Depends(get_db)):
    protect(response)
    limits(db)
    stmt = select(Suppression)
    for column, value in ((Suppression.device_uid, device_uid), (Suppression.window_uid, window_uid),
                          (Suppression.event_kind, event_kind)):
        if value is not None:
            stmt = stmt.where(column == value)
    total = db.scalar(select(func.count()).select_from(stmt.subquery())) or 0
    rows = db.scalars(stmt.order_by(Suppression.decided_at.desc(), Suppression.suppression_uid.desc())
                      .offset(offset).limit(limit))
    fields = ("suppression_uid", "window_uid", "device_uid", "event_kind", "event_ref",
              "event_at", "decided_at", "matched_at")
    return {"total": total, "limit": limit, "offset": offset,
            "suppressions": [{f: getattr(r, f) for f in fields} for r in rows]}


@router.get("/windows/{window_uid}")
def detail(window_uid: UUID, response: Response, db: Session = Depends(get_db)):
    protect(response)
    limits(db)
    row = db.get(Window, window_uid)
    if row is None:
        raise HTTPException(404, "window_not_found")
    return view(row, target_map(db, [window_uid]).get(window_uid, []), datetime.now(timezone.utc))


@router.post("/windows", status_code=201)
def create(request: MaintenanceRequest, response: Response, db: Session = Depends(get_db)):
    protect(response, write=True)
    try:
        limits(db)
        row = create_window(db, request)
        result = view(row, target_map(db, [row.window_uid]).get(row.window_uid, []),
                      datetime.now(timezone.utc))
        db.commit()
        return result
    except MaintenanceError as exc:
        db.rollback()
        raise error_response(exc) from None
    except SQLAlchemyError:
        db.rollback()
        raise HTTPException(503, "maintenance_storage_unavailable") from None


@router.post("/windows/{window_uid}/cancel")
def cancel(window_uid: UUID, response: Response, db: Session = Depends(get_db)):
    protect(response, write=True)
    try:
        limits(db)
        row = cancel_window(db, window_uid)
        result = view(row, target_map(db, [window_uid]).get(window_uid, []), datetime.now(timezone.utc))
        db.commit()
        return result
    except MaintenanceError as exc:
        db.rollback()
        raise error_response(exc) from None
    except SQLAlchemyError:
        db.rollback()
        raise HTTPException(503, "maintenance_storage_unavailable") from None
