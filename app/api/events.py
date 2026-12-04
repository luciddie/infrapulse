"""Read-only device event timeline."""
from fastapi import APIRouter, Depends, HTTPException, Query
from sqlalchemy import select, func
from sqlalchemy.orm import Session

from app.database import get_db
from app.models.device import Device
from app.models.device_event import DeviceEvent
from app.services.change_detection import EventType

router = APIRouter(prefix="/api", tags=["Device Events"])


def _events(db: Session, device_id: int | None, event_type: EventType | None,
            limit: int, offset: int) -> dict:
    conditions = []
    if device_id is not None:
        conditions.append(DeviceEvent.device_id == device_id)
    if event_type is not None:
        conditions.append(DeviceEvent.event_type == event_type)
    total = db.scalar(select(func.count(DeviceEvent.id)).where(*conditions)) or 0
    rows = db.execute(
        select(DeviceEvent, Device.device_uid)
        .join(Device, Device.id == DeviceEvent.device_id)
        .where(*conditions)
        .order_by(DeviceEvent.id.desc())
        .offset(offset).limit(limit)
    ).all()
    return {
        "total": total, "limit": limit, "offset": offset,
        "events": [
            {"id": event.id, "device_id": event.device_id,
             "device_uid": str(uid), "event_type": event.event_type,
             "source": event.source, "details": event.details,
             "created_at": event.created_at}
            for event, uid in rows
        ],
    }


@router.get("/events")
def list_events(
    device_id: int | None = Query(default=None, ge=1),
    event_type: EventType | None = None,
    limit: int = Query(default=50, ge=1, le=200),
    offset: int = Query(default=0, ge=0),
    db: Session = Depends(get_db),
):
    return _events(db, device_id, event_type, limit, offset)


@router.get("/devices/{device_id}/events")
def device_events(
    device_id: int,
    event_type: EventType | None = None,
    limit: int = Query(default=50, ge=1, le=200),
    offset: int = Query(default=0, ge=0),
    db: Session = Depends(get_db),
):
    if db.get(Device, device_id) is None:
        raise HTTPException(status_code=404, detail="Device not found")
    return _events(db, device_id, event_type, limit, offset)
