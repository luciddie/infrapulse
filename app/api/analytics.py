"""SLA, Availability, MTTR/MTBF, latency, and packet-loss analytics API."""

from datetime import datetime
from typing import Literal

from fastapi import APIRouter, Depends, HTTPException, Query, Request
from sqlalchemy.orm import Session

from app.database import get_db
from app.models.device import Device
from app.security import ensure_site_access, get_allowed_site_ids
from app.services.sla_analytics import compute_device_timeseries, compute_sla_analytics

router = APIRouter(prefix="/api/analytics", tags=["Analytics"])


@router.get("/sla")
def get_sla_analytics(
    request: Request,
    window: Literal["24h", "7d", "30d", "90d", "custom"] = Query(default="24h"),
    start_at: datetime | None = Query(default=None),
    end_at: datetime | None = Query(default=None),
    sla_target: float = Query(default=99.9, ge=50.0, le=100.0),
    group_id: int | None = Query(default=None, ge=1),
    site_id: int | None = Query(default=None, ge=1),
    q: str | None = Query(default=None, max_length=200),
    limit: int = Query(default=100, ge=1, le=500),
    offset: int = Query(default=0, ge=0),
    db: Session = Depends(get_db),
):
    allowed = get_allowed_site_ids(request, db)
    if site_id is not None:
        ensure_site_access(request, db, site_id)
    try:
        res = compute_sla_analytics(
            db,
            window=window,
            start_at=start_at,
            end_at=end_at,
            sla_target_pct=sla_target,
            group_id=group_id,
            q=q,
            limit=limit,
            offset=offset,
        )
        if site_id is not None or allowed is not None:
            from sqlalchemy import select
            dev_stmt = select(Device.id)
            if site_id is not None:
                dev_stmt = dev_stmt.where(Device.site_id == site_id)
            if allowed is not None:
                dev_stmt = dev_stmt.where(Device.site_id.in_(allowed))
            allowed_dev_ids = set(db.scalars(dev_stmt).all())
            if isinstance(res.get("devices"), list):
                res["devices"] = [d for d in res["devices"] if d.get("device_id") in allowed_dev_ids]
        return res
    except ValueError as exc:
        raise HTTPException(status_code=422, detail=str(exc)) from exc


@router.get("/sla/devices/{device_id}/timeseries")
def get_device_sla_timeseries(
    device_id: int,
    request: Request,
    window: Literal["24h", "7d", "30d", "90d", "custom"] = Query(default="24h"),
    start_at: datetime | None = Query(default=None),
    end_at: datetime | None = Query(default=None),
    bucket_minutes: int | None = Query(default=None, ge=1, le=1440),
    db: Session = Depends(get_db),
):
    dev = db.get(Device, device_id)
    if dev is not None:
        ensure_site_access(request, db, dev.site_id)
    try:
        result = compute_device_timeseries(
            db,
            device_id=device_id,
            window=window,
            start_at=start_at,
            end_at=end_at,
            bucket_minutes=bucket_minutes,
        )
    except ValueError as exc:
        raise HTTPException(status_code=422, detail=str(exc)) from exc
    if result is None:
        raise HTTPException(status_code=404, detail="Device not found")
    return result
