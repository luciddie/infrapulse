"""Unified Infrastructure Change Stream API with multi-site RBAC filtering."""

from __future__ import annotations

from datetime import datetime
from typing import Literal

from fastapi import APIRouter, Depends, HTTPException, Query, Request
from sqlalchemy import func, or_, select
from sqlalchemy.orm import Session

from app.database import get_db
from app.models.device import Device
from app.models.infrastructure_change import InfrastructureChange
from app.security import ensure_site_access, get_allowed_site_ids

router = APIRouter(prefix="/api", tags=["Infrastructure Changes"])

ChangeCategory = Literal[
    "device_lifecycle",
    "ip_mac_change",
    "topology_link",
    "config_change",
    "flapping",
    "incident",
]
ChangeSeverity = Literal["info", "warning", "critical"]


def _serialize_change(row: InfrastructureChange, device: Device | None = None) -> dict:
    return {
        "id": row.id,
        "change_uid": str(row.change_uid),
        "site_id": row.site_id,
        "device_id": row.device_id,
        "device_uid": str(device.device_uid) if device and device.device_uid else None,
        "ip_address": device.ip_address if device else None,
        "hostname": device.hostname if device else None,
        "category": row.category,
        "event_type": row.event_type,
        "severity": row.severity,
        "source": row.source,
        "summary": row.summary,
        "details": row.details or {},
        "created_at": row.created_at.isoformat() if row.created_at else None,
    }


def _query_changes(
    db: Session,
    *,
    site_id: int | None,
    allowed_site_ids: set[int] | None,
    device_id: int | None,
    category: ChangeCategory | None,
    severity: ChangeSeverity | None,
    event_type: str | None,
    start_at: datetime | None,
    end_at: datetime | None,
    q: str | None,
    limit: int,
    offset: int,
) -> dict:
    conditions = []
    if site_id is not None:
        conditions.append(InfrastructureChange.site_id == site_id)
    if allowed_site_ids is not None:
        conditions.append(InfrastructureChange.site_id.in_(allowed_site_ids))
    if device_id is not None:
        conditions.append(InfrastructureChange.device_id == device_id)
    if category is not None:
        conditions.append(InfrastructureChange.category == category)
    if severity is not None:
        conditions.append(InfrastructureChange.severity == severity)
    if event_type and event_type.strip():
        conditions.append(InfrastructureChange.event_type == event_type.strip())
    if start_at is not None:
        conditions.append(InfrastructureChange.created_at >= start_at)
    if end_at is not None:
        conditions.append(InfrastructureChange.created_at <= end_at)

    base_stmt = select(InfrastructureChange).where(*conditions)
    count_stmt = select(func.count(InfrastructureChange.id)).where(*conditions)

    if q and q.strip():
        term = q.strip()
        search_cond = or_(
            InfrastructureChange.summary.icontains(term, autoescape=True),
            InfrastructureChange.event_type.icontains(term, autoescape=True),
            InfrastructureChange.source.icontains(term, autoescape=True),
            Device.ip_address.icontains(term, autoescape=True),
            Device.hostname.icontains(term, autoescape=True),
        )
        base_stmt = base_stmt.outerjoin(Device, Device.id == InfrastructureChange.device_id).where(search_cond)
        count_stmt = count_stmt.outerjoin(Device, Device.id == InfrastructureChange.device_id).where(search_cond)

    total = int(db.scalar(count_stmt) or 0)
    rows = list(
        db.scalars(
            base_stmt.order_by(InfrastructureChange.created_at.desc(), InfrastructureChange.id.desc())
            .offset(offset)
            .limit(limit)
        ).all()
    )
    dev_ids = {r.device_id for r in rows if r.device_id is not None}
    dev_map = (
        {d.id: d for d in db.scalars(select(Device).where(Device.id.in_(dev_ids))).all()}
        if dev_ids
        else {}
    )
    return {
        "total": total,
        "limit": limit,
        "offset": offset,
        "changes": [_serialize_change(r, dev_map.get(r.device_id) if r.device_id else None) for r in rows],
    }


@router.get("/changes")
def list_changes(
    request: Request,
    site_id: int | None = Query(default=None, ge=1),
    device_id: int | None = Query(default=None, ge=1),
    category: ChangeCategory | None = None,
    severity: ChangeSeverity | None = None,
    event_type: str | None = Query(default=None, max_length=64),
    start_at: datetime | None = Query(default=None),
    end_at: datetime | None = Query(default=None),
    q: str | None = Query(default=None, max_length=120),
    limit: int = Query(default=50, ge=1, le=200),
    offset: int = Query(default=0, ge=0),
    db: Session = Depends(get_db),
):
    allowed = get_allowed_site_ids(request, db)
    if site_id is not None:
        ensure_site_access(request, db, site_id)
    if device_id is not None:
        dev = db.get(Device, device_id)
        if dev is not None:
            ensure_site_access(request, db, dev.site_id)
    return _query_changes(
        db,
        site_id=site_id,
        allowed_site_ids=allowed,
        device_id=device_id,
        category=category,
        severity=severity,
        event_type=event_type,
        start_at=start_at,
        end_at=end_at,
        q=q,
        limit=limit,
        offset=offset,
    )


@router.get("/devices/{device_id}/changes")
def device_changes(
    device_id: int,
    request: Request,
    category: ChangeCategory | None = None,
    severity: ChangeSeverity | None = None,
    start_at: datetime | None = Query(default=None),
    end_at: datetime | None = Query(default=None),
    limit: int = Query(default=50, ge=1, le=200),
    offset: int = Query(default=0, ge=0),
    db: Session = Depends(get_db),
):
    dev = db.get(Device, device_id)
    if dev is None:
        raise HTTPException(status_code=404, detail="Device not found")
    ensure_site_access(request, db, dev.site_id)
    return _query_changes(
        db,
        site_id=None,
        allowed_site_ids=None,
        device_id=device_id,
        category=category,
        severity=severity,
        event_type=None,
        start_at=start_at,
        end_at=end_at,
        q=None,
        limit=limit,
        offset=offset,
    )
