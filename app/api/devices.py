import csv
import io
import json

from typing import Literal

from fastapi import APIRouter, Depends, HTTPException, Query
from fastapi.encoders import jsonable_encoder
from fastapi.responses import Response
from sqlalchemy import select, func
from sqlalchemy.orm import Session

from app.database import get_db
from app.models.asset import DeviceGroup, DeviceGroupMember, DeviceTag
from app.models.device import Device
from app.models.device_audit import DeviceAudit
from app.models.device_ip_history import DeviceIpHistory
from app.models.device_metadata import DeviceMetadataUpdate
from app.models.ip_conflict import IpConflict
from app.repositories.devices import (
    list_devices,
    count_devices, _device_filters
)


router = APIRouter(
    prefix="/api",
    tags=["Devices"]
)


def serialize_device(
    device: Device,
    *,
    tags: list[str] | None = None,
    groups: list[dict] | None = None,
) -> dict:
    return {
        "id": device.id,
        "device_uid": str(device.device_uid),
        "ip_address": device.ip_address,
        "mac_address": device.mac_address,
        "hostname": device.hostname,
        "vendor": device.vendor,
        "status": device.status,
        "display_name": device.display_name,
        "category": device.category,
        "site": device.site,
        "location": device.location,
        "floor": device.floor,
        "zone": device.zone,
        "asset_tag": device.asset_tag,
        "notes": device.notes,
        "tags": tags if tags is not None else [],
        "groups": groups if groups is not None else [],
        "first_seen": device.first_seen,
        "last_seen": device.last_seen,
        "created_at": device.created_at,
        "updated_at": device.updated_at
    }


def _load_asset_maps(db: Session, device_ids: list[int]) -> tuple[dict[int, list[str]], dict[int, list[dict]]]:
    if not device_ids:
        return {}, {}
    tag_rows = db.execute(
        select(DeviceTag.device_id, DeviceTag.tag)
        .where(DeviceTag.device_id.in_(device_ids))
        .order_by(DeviceTag.tag.asc())
    ).all()
    tags_map: dict[int, list[str]] = {}
    for dev_id, tag in tag_rows:
        tags_map.setdefault(dev_id, []).append(tag)

    group_rows = db.execute(
        select(DeviceGroupMember.device_id, DeviceGroup.id, DeviceGroup.name)
        .join(DeviceGroup, DeviceGroup.id == DeviceGroupMember.group_id)
        .where(DeviceGroupMember.device_id.in_(device_ids))
        .order_by(DeviceGroup.name.asc())
    ).all()
    groups_map: dict[int, list[dict]] = {}
    for dev_id, grp_id, grp_name in group_rows:
        groups_map.setdefault(dev_id, []).append({"id": grp_id, "name": grp_name})
    return tags_map, groups_map


@router.get("/devices")
def get_devices(
    limit: int = Query(default=100, ge=1, le=500),
    offset: int = Query(default=0, ge=0),
    q: str | None = Query(default=None, max_length=255, pattern=r"^[^\x00]*$"),
    status: Literal["online", "offline", "unknown"] | None = None,
    site: str | None = Query(default=None, max_length=120, pattern=r"^[^\x00]*$"),
    floor: str | None = Query(default=None, max_length=40, pattern=r"^[^\x00]*$"),
    zone: str | None = Query(default=None, max_length=120, pattern=r"^[^\x00]*$"),
    category: str | None = Query(default=None, max_length=80, pattern=r"^[^\x00]*$"),
    tag: str | None = Query(default=None, max_length=64, pattern=r"^[^\x00]*$"),
    group_id: int | None = Query(default=None, ge=1),
    sort: Literal["id", "ip", "hostname", "vendor", "last_seen", "status"] = "id",
    direction: Literal["asc", "desc"] = "asc",
    db: Session = Depends(get_db)
):
    devices = list_devices(
        db,
        limit=limit,
        offset=offset,
        query=q,
        status=status,
        site=site,
        floor=floor,
        zone=zone,
        category=category,
        tag=tag,
        group_id=group_id,
        sort=sort,
        direction=direction,
    )
    tags_map, groups_map = _load_asset_maps(db, [d.id for d in devices])

    return {
        "total": count_devices(
            db,
            query=q,
            status=status,
            site=site,
            floor=floor,
            zone=zone,
            category=category,
            tag=tag,
            group_id=group_id,
        ),
        "limit": limit,
        "offset": offset,
        "devices": [
            serialize_device(
                device,
                tags=tags_map.get(device.id, []),
                groups=groups_map.get(device.id, []),
            )
            for device in devices
        ]
    }


@router.get("/devices/export")
def export_devices(
    format: Literal["csv", "json"] = "csv",
    q: str | None = Query(default=None, max_length=255, pattern=r"^[^\x00]*$"),
    status: Literal["online", "offline", "unknown"] | None = None,
    db: Session = Depends(get_db),
):
    # Bound memory and response size; never silently truncate an export.
    max_rows = 10000
    rows = db.scalars(select(Device).where(
        *_device_filters(q, status)
    ).order_by(Device.id).limit(max_rows + 1)).all()
    if len(rows) > max_rows:
        raise HTTPException(status_code=413, detail="Export exceeds 10000 devices; narrow the filters")
    records = jsonable_encoder([serialize_device(row) for row in rows])
    headers = {"Content-Disposition": f'attachment; filename="infrapulse-devices.{format}"',
               "Cache-Control": "no-store"}
    if format == "json":
        return Response(json.dumps({"total": len(records), "devices": records}, ensure_ascii=False),
                        media_type="application/json", headers=headers)
    fields = ("id", "device_uid", "ip_address", "mac_address", "hostname", "vendor", "status",
              "display_name", "category", "site", "location", "floor", "zone", "asset_tag",
              "notes", "tags", "groups", "first_seen", "last_seen", "created_at", "updated_at")
    output = io.StringIO(newline="")
    writer = csv.DictWriter(output, fieldnames=fields, extrasaction="ignore")
    writer.writeheader()
    for record in records:
        row_out = dict(record)
        if isinstance(row_out.get("tags"), list):
            row_out["tags"] = ",".join(str(t) for t in row_out["tags"])
        if isinstance(row_out.get("groups"), list):
            row_out["groups"] = ",".join(g.get("name", "") for g in row_out["groups"] if isinstance(g, dict))
        # Spreadsheet formula injection: neutralize untrusted leading operators.
        writer.writerow({key: "'" + value if isinstance(value, str) and
                         (value.lstrip().startswith(("=", "+", "-", "@")) or
                          value.startswith(("\t", "\r", "\n"))) else value
                         for key, value in row_out.items()})
    return Response("\ufeff" + output.getvalue(), media_type="text/csv; charset=utf-8", headers=headers)


@router.get("/devices/summary")
def device_summary(db: Session = Depends(get_db)):
    counts = dict(db.execute(select(Device.status, func.count(Device.id)).group_by(Device.status)).all())
    total = sum(counts.values())
    return {"total": total, "online": counts.get("online", 0),
            "offline": counts.get("offline", 0),
            "unknown": total - counts.get("online", 0) - counts.get("offline", 0)}


@router.get("/devices/{device_id}")
def get_device(
    device_id: int,
    db: Session = Depends(get_db)
):
    device = db.get(Device, device_id)

    if device is None:
        raise HTTPException(
            status_code=404,
            detail="Device not found"
        )

    return serialize_device(device)

@router.patch("/devices/{device_id}")
def update_device_metadata(
    device_id: int,
    payload: DeviceMetadataUpdate,
    db: Session = Depends(get_db),
):
    device = db.scalar(
        select(Device).where(Device.id == device_id).with_for_update()
    )
    if device is None:
        raise HTTPException(status_code=404, detail="Device not found")
    changes = {}
    for field, value in payload.model_dump(exclude_unset=True).items():
        previous = getattr(device, field)
        if previous != value:
            changes[field] = {"before": previous, "after": value}
            setattr(device, field, value)
    if changes:
        db.add(DeviceAudit(
            device_id=device_id,
            action="metadata_updated",
            changes=changes,
        ))
    db.commit()
    db.refresh(device)
    return serialize_device(device)


@router.get("/devices/{device_id}/audit")
def get_device_audit(
    device_id: int,
    limit: int = Query(default=50, ge=1, le=100),
    offset: int = Query(default=0, ge=0),
    db: Session = Depends(get_db),
):
    if db.get(Device, device_id) is None:
        raise HTTPException(status_code=404, detail="Device not found")
    condition = DeviceAudit.device_id == device_id
    entries = db.scalars(
        select(DeviceAudit).where(condition)
        .order_by(DeviceAudit.id.desc()).offset(offset).limit(limit)
    ).all()
    return {
        "total": db.scalar(select(func.count(DeviceAudit.id)).where(condition)),
        "limit": limit,
        "offset": offset,
        "entries": [
            {"id": e.id, "device_id": e.device_id, "action": e.action,
             "changes": e.changes, "created_at": e.created_at}
            for e in entries
        ],
    }


@router.get("/devices/{device_id}/ip-history")
def get_device_ip_history(
    device_id: int,
    limit: int = Query(default=50, ge=1, le=200),
    offset: int = Query(default=0, ge=0),
    db: Session = Depends(get_db),
):
    device = db.get(Device, device_id)
    if device is None:
        raise HTTPException(status_code=404, detail="Device not found")
    condition = DeviceIpHistory.device_id == device_id
    rows = db.scalars(
        select(DeviceIpHistory)
        .where(condition)
        .order_by(DeviceIpHistory.last_seen.desc(), DeviceIpHistory.id.desc())
        .offset(offset)
        .limit(limit)
    ).all()
    return {
        "device_id": device_id,
        "device_uid": str(device.device_uid),
        "total": db.scalar(select(func.count(DeviceIpHistory.id)).where(condition)) or 0,
        "entries": [
            {
                "id": r.id,
                "ip_address": r.ip_address,
                "mac_address": r.mac_address,
                "is_current": r.is_current,
                "first_seen": r.first_seen,
                "last_seen": r.last_seen,
            }
            for r in rows
        ],
    }


@router.get("/ip-conflicts")
def list_ip_conflicts(
    status: Literal["open", "resolved"] | None = "open",
    limit: int = Query(default=50, ge=1, le=200),
    offset: int = Query(default=0, ge=0),
    db: Session = Depends(get_db),
):
    cond = [IpConflict.status == status] if status else []
    rows = db.scalars(
        select(IpConflict)
        .where(*cond)
        .order_by(IpConflict.last_seen_at.desc(), IpConflict.id.desc())
        .offset(offset)
        .limit(limit)
    ).all()
    total = db.scalar(select(func.count(IpConflict.id)).where(*cond)) or 0
    return {
        "total": total,
        "conflicts": [
            {
                "id": c.id,
                "ip_address": c.ip_address,
                "observed_macs": c.observed_macs,
                "device_ids": c.device_ids,
                "status": c.status,
                "detected_at": c.detected_at,
                "last_seen_at": c.last_seen_at,
            }
            for c in rows
        ],
    }
