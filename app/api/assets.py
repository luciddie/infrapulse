from typing import Literal

from fastapi import APIRouter, Depends, HTTPException
from pydantic import BaseModel, ConfigDict, Field
from sqlalchemy import delete, func, select
from sqlalchemy.orm import Session

from app.database import get_db
from app.models.asset import DeviceGroup, DeviceGroupMember, DeviceTag
from app.models.device import Device
from app.models.ip_conflict import IpConflict

router = APIRouter(prefix="/api", tags=["Asset Management"])


class GroupCreate(BaseModel):
    model_config = ConfigDict(extra="forbid", str_strip_whitespace=True)

    name: str = Field(min_length=1, max_length=80)
    description: str | None = Field(default=None, max_length=500)


class GroupDevicesAssign(BaseModel):
    model_config = ConfigDict(extra="forbid")

    device_ids: list[int] = Field(min_length=1, max_length=500)


class BulkDeviceOperation(BaseModel):
    model_config = ConfigDict(extra="forbid", str_strip_whitespace=True)

    confirm: bool
    device_ids: list[int] = Field(min_length=1, max_length=500)
    group_id: int | None = Field(default=None, ge=1)
    add_tags: list[str] = Field(default_factory=list, max_length=20)
    remove_tags: list[str] = Field(default_factory=list, max_length=20)
    category: str | None = Field(default=None, max_length=80)
    site: str | None = Field(default=None, max_length=120)
    location: str | None = Field(default=None, max_length=255)
    floor: str | None = Field(default=None, max_length=40)
    zone: str | None = Field(default=None, max_length=120)


@router.get("/groups")
@router.get("/asset-groups")
def list_groups(db: Session = Depends(get_db)):
    groups = db.scalars(select(DeviceGroup).order_by(DeviceGroup.name.asc())).all()
    counts = dict(
        db.execute(
            select(DeviceGroupMember.group_id, func.count(DeviceGroupMember.id))
            .group_by(DeviceGroupMember.group_id)
        ).all()
    )
    return {
        "total": len(groups),
        "groups": [
            {
                "id": g.id,
                "name": g.name,
                "description": g.description,
                "device_count": counts.get(g.id, 0),
                "created_at": g.created_at,
            }
            for g in groups
        ],
    }


@router.post("/groups", status_code=201)
def create_group(payload: GroupCreate, db: Session = Depends(get_db)):
    existing = db.scalar(select(DeviceGroup).where(DeviceGroup.name == payload.name))
    if existing is not None:
        raise HTTPException(status_code=409, detail="Group name already exists")
    group = DeviceGroup(name=payload.name, description=payload.description)
    db.add(group)
    db.commit()
    db.refresh(group)
    return {
        "id": group.id,
        "name": group.name,
        "description": group.description,
        "device_count": 0,
        "created_at": group.created_at,
    }


@router.delete("/groups/{group_id}")
def delete_group(group_id: int, db: Session = Depends(get_db)):
    group = db.get(DeviceGroup, group_id)
    if group is None:
        raise HTTPException(status_code=404, detail="Group not found")
    db.delete(group)
    db.commit()
    return {"deleted": True, "id": group_id}


@router.post("/groups/{group_id}/devices")
def assign_devices_to_group(
    group_id: int,
    payload: GroupDevicesAssign,
    db: Session = Depends(get_db),
):
    if db.get(DeviceGroup, group_id) is None:
        raise HTTPException(status_code=404, detail="Group not found")
    existing_ids = set(
        db.scalars(select(Device.id).where(Device.id.in_(payload.device_ids))).all()
    )
    missing = sorted(set(payload.device_ids) - existing_ids)
    if missing:
        raise HTTPException(status_code=404, detail=f"Devices not found: {missing}")
    already = set(
        db.scalars(
            select(DeviceGroupMember.device_id).where(
                DeviceGroupMember.group_id == group_id,
                DeviceGroupMember.device_id.in_(payload.device_ids),
            )
        ).all()
    )
    added = 0
    for dev_id in set(payload.device_ids) - already:
        db.add(DeviceGroupMember(group_id=group_id, device_id=dev_id))
        added += 1
    db.commit()
    return {"group_id": group_id, "added": added}


@router.delete("/groups/{group_id}/devices/{device_id}")
def remove_device_from_group(group_id: int, device_id: int, db: Session = Depends(get_db)):
    db.execute(
        delete(DeviceGroupMember).where(
            DeviceGroupMember.group_id == group_id,
            DeviceGroupMember.device_id == device_id,
        )
    )
    db.commit()
    return {"removed": True, "group_id": group_id, "device_id": device_id}


@router.post("/devices/bulk")
def bulk_update_devices(payload: BulkDeviceOperation, db: Session = Depends(get_db)):
    if not payload.confirm:
        raise HTTPException(status_code=400, detail="Bulk operation requires confirm=true")

    devices = list(
        db.scalars(
            select(Device).where(Device.id.in_(payload.device_ids)).with_for_update()
        ).all()
    )
    found_ids = {d.id for d in devices}
    missing = sorted(set(payload.device_ids) - found_ids)
    if missing:
        raise HTTPException(status_code=404, detail=f"Devices not found: {missing}")

    if payload.group_id is not None and db.get(DeviceGroup, payload.group_id) is None:
        raise HTTPException(status_code=404, detail="Group not found")

    fields_set = payload.model_fields_set
    for device in devices:
        for attr in ("category", "site", "location", "floor", "zone"):
            if attr in fields_set:
                setattr(device, attr, getattr(payload, attr))

    if payload.group_id is not None:
        already = set(
            db.scalars(
                select(DeviceGroupMember.device_id).where(
                    DeviceGroupMember.group_id == payload.group_id,
                    DeviceGroupMember.device_id.in_(found_ids),
                )
            ).all()
        )
        for dev_id in found_ids - already:
            db.add(DeviceGroupMember(group_id=payload.group_id, device_id=dev_id))

    if payload.remove_tags:
        clean_remove = [t.strip() for t in payload.remove_tags if t.strip()]
        if clean_remove:
            db.execute(
                delete(DeviceTag).where(
                    DeviceTag.device_id.in_(found_ids),
                    DeviceTag.tag.in_(clean_remove),
                )
            )

    if payload.add_tags:
        clean_add = {t.strip()[:64] for t in payload.add_tags if t.strip()}
        existing_pairs = set(
            db.execute(
                select(DeviceTag.device_id, DeviceTag.tag).where(
                    DeviceTag.device_id.in_(found_ids),
                    DeviceTag.tag.in_(clean_add),
                )
            ).all()
        )
        for dev_id in found_ids:
            for tag in clean_add:
                if (dev_id, tag) not in existing_pairs:
                    db.add(DeviceTag(device_id=dev_id, tag=tag))

    db.commit()
    return {"updated": len(devices), "device_ids": sorted(found_ids)}


@router.get("/inventory/report")
def get_inventory_report(db: Session = Depends(get_db)):
    total = db.scalar(select(func.count(Device.id))) or 0
    by_status = dict(
        db.execute(select(Device.status, func.count(Device.id)).group_by(Device.status)).all()
    )
    by_category = [
        {"category": cat or "Uncategorized", "count": cnt}
        for cat, cnt in db.execute(
            select(Device.category, func.count(Device.id)).group_by(Device.category)
        ).all()
    ]
    by_site = [
        {"site": s or "Unassigned", "count": cnt}
        for s, cnt in db.execute(
            select(Device.site, func.count(Device.id)).group_by(Device.site)
        ).all()
    ]
    by_group = [
        {"id": gid, "name": name, "count": cnt}
        for gid, name, cnt in db.execute(
            select(DeviceGroup.id, DeviceGroup.name, func.count(DeviceGroupMember.id))
            .outerjoin(DeviceGroupMember, DeviceGroup.id == DeviceGroupMember.group_id)
            .group_by(DeviceGroup.id, DeviceGroup.name)
            .order_by(DeviceGroup.name.asc())
        ).all()
    ]
    open_conflicts = db.scalar(
        select(func.count(IpConflict.id)).where(IpConflict.status == "open")
    ) or 0
    return {
        "total_devices": total,
        "by_status": by_status,
        "by_category": by_category,
        "by_site": by_site,
        "by_group": by_group,
        "open_ip_conflicts": open_conflicts,
    }
