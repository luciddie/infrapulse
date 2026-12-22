import csv
import io
import json

from typing import Literal

from fastapi import APIRouter, Depends, HTTPException, Query, Request
from fastapi.encoders import jsonable_encoder
from fastapi.responses import Response
from pydantic import BaseModel, Field
from sqlalchemy import select, func
from sqlalchemy.orm import Session

from app.database import get_db
from app.security import ensure_site_access, get_allowed_site_ids
from app.models.asset import DeviceGroup, DeviceGroupMember, DeviceTag
from app.models.device import Device
from app.models.device_audit import DeviceAudit
from app.models.device_ip_history import DeviceIpHistory
from app.models.device_metadata import DeviceMetadataUpdate
from app.models.health_check import HealthCheck
from app.models.ip_conflict import IpConflict
from app.models.scan_result import ScanResult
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
        "site_id": device.site_id,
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
    request: Request,
    limit: int = Query(default=100, ge=1, le=500),
    offset: int = Query(default=0, ge=0),
    q: str | None = Query(default=None, max_length=255, pattern=r"^[^\x00]*$"),
    status: Literal["online", "offline", "unknown"] | None = None,
    site: str | None = Query(default=None, max_length=120, pattern=r"^[^\x00]*$"),
    site_id: int | None = Query(default=None, ge=1),
    floor: str | None = Query(default=None, max_length=40, pattern=r"^[^\x00]*$"),
    zone: str | None = Query(default=None, max_length=120, pattern=r"^[^\x00]*$"),
    category: str | None = Query(default=None, max_length=80, pattern=r"^[^\x00]*$"),
    vendor: str | None = Query(default=None, max_length=120, pattern=r"^[^\x00]*$"),
    tag: str | None = Query(default=None, max_length=64, pattern=r"^[^\x00]*$"),
    group_id: int | None = Query(default=None, ge=1),
    sort: Literal["id", "ip", "hostname", "vendor", "last_seen", "status"] = "id",
    direction: Literal["asc", "desc"] = "asc",
    db: Session = Depends(get_db)
):
    allowed = get_allowed_site_ids(request, db)
    if site_id is not None:
        ensure_site_access(request, db, site_id)
    devices = list_devices(
        db,
        limit=limit,
        offset=offset,
        query=q,
        status=status,
        site=site,
        site_id=site_id,
        allowed_site_ids=allowed,
        floor=floor,
        zone=zone,
        category=category,
        vendor=vendor,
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
            site_id=site_id,
            allowed_site_ids=allowed,
            floor=floor,
            zone=zone,
            category=category,
            vendor=vendor,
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
    request: Request,
    format: Literal["csv", "json"] = "csv",
    q: str | None = Query(default=None, max_length=255, pattern=r"^[^\x00]*$"),
    status: Literal["online", "offline", "unknown"] | None = None,
    site: str | None = Query(default=None, max_length=120, pattern=r"^[^\x00]*$"),
    site_id: int | None = Query(default=None, ge=1),
    category: str | None = Query(default=None, max_length=80, pattern=r"^[^\x00]*$"),
    vendor: str | None = Query(default=None, max_length=120, pattern=r"^[^\x00]*$"),
    db: Session = Depends(get_db),
):
    allowed = get_allowed_site_ids(request, db)
    if site_id is not None:
        ensure_site_access(request, db, site_id)
    # Bound memory and response size; never silently truncate an export.
    max_rows = 10000
    rows = db.scalars(select(Device).where(
        *_device_filters(q, status, site=site, site_id=site_id, allowed_site_ids=allowed, category=category, vendor=vendor)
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


@router.get("/devices/facets")
def get_device_facets(db: Session = Depends(get_db)):
    """Return distinct vendors, categories, and sites for inventory filters."""
    vendors = [
        v for v in db.scalars(select(Device.vendor).where(Device.vendor.is_not(None)).distinct().order_by(Device.vendor.asc()))
        if v and v.strip()
    ]
    categories = [
        c for c in db.scalars(select(Device.category).where(Device.category.is_not(None)).distinct().order_by(Device.category.asc()))
        if c and c.strip()
    ]
    sites = [
        s for s in db.scalars(select(Device.site).where(Device.site.is_not(None)).distinct().order_by(Device.site.asc()))
        if s and s.strip()
    ]
    return {"vendors": vendors, "categories": categories, "sites": sites}


@router.get("/devices/{device_id}/details-bundle")
def get_device_details_bundle(device_id: int, request: Request, db: Session = Depends(get_db)):
    """Return interfaces, topology connections, and associated incidents for Device Inspector."""
    from app.models.incident import Incident
    from app.models.topology import NeighborObservation, NetworkInterface

    device = db.get(Device, device_id)
    if device is None:
        raise HTTPException(status_code=404, detail="Device not found")
    ensure_site_access(request, db, device.site_id)

    ifaces = list(
        db.scalars(
            select(NetworkInterface)
            .where(NetworkInterface.device_id == device_id)
            .order_by(NetworkInterface.name.asc())
            .limit(100)
        )
    )
    iface_ids = [i.id for i in ifaces]
    iface_by_id = {i.id: i for i in ifaces}

    cond = (
        or_(NeighborObservation.local_interface_id.in_(iface_ids), NeighborObservation.remote_device_id == device_id)
        if iface_ids
        else (NeighborObservation.remote_device_id == device_id)
    )
    neighbors = list(
        db.scalars(
            select(NeighborObservation)
            .where(cond)
            .limit(100)
        )
    )
    connections = [
        {
            "protocol": obs.protocol,
            "local_port": iface_by_id[obs.local_interface_id].name if obs.local_interface_id in iface_by_id else obs.remote_port_id,
            "remote_name": obs.remote_system_name or obs.remote_management_address or obs.remote_chassis_id,
            "remote_port": obs.remote_port_id,
            "remote_device_id": obs.remote_device_id,
            "last_seen": obs.last_seen.isoformat() if obs.last_seen else None,
        }
        for obs in neighbors
    ]

    incidents = list(
        db.scalars(
            select(Incident)
            .where(Incident.device_id == device_id)
            .order_by(Incident.started_at.desc())
            .limit(20)
        )
    )

    return {
        "device_id": device_id,
        "interfaces": [
            {
                "id": i.id,
                "name": i.name,
                "mac_address": i.mac_address,
                "admin_status": i.admin_status,
                "oper_status": i.oper_status,
                "speed_bps": i.speed_bps,
                "last_seen": i.last_seen.isoformat() if i.last_seen else None,
            }
            for i in ifaces
        ],
        "connections": connections,
        "incidents": [
            {
                "id": inc.id,
                "status": inc.status,
                "severity": inc.severity,
                "reason": inc.reason,
                "started_at": inc.started_at.isoformat() if inc.started_at else None,
                "resolved_at": inc.resolved_at.isoformat() if inc.resolved_at else None,
                "acknowledged_by": inc.acknowledged_by,
            }
            for inc in incidents
        ],
    }


@router.get("/devices/summary")
def device_summary(
    request: Request,
    site_id: int | None = Query(default=None, ge=1),
    db: Session = Depends(get_db),
):
    allowed = get_allowed_site_ids(request, db)
    if site_id is not None:
        ensure_site_access(request, db, site_id)
    stmt = select(Device.status, func.count(Device.id))
    if site_id is not None:
        stmt = stmt.where(Device.site_id == site_id)
    if allowed is not None:
        stmt = stmt.where(Device.site_id.in_(allowed))
    counts = dict(db.execute(stmt.group_by(Device.status)).all())
    total = sum(counts.values())
    return {"total": total, "online": counts.get("online", 0),
            "offline": counts.get("offline", 0),
            "unknown": total - counts.get("online", 0) - counts.get("offline", 0)}


@router.get("/devices/{device_id}")
def get_device(
    device_id: int,
    request: Request,
    db: Session = Depends(get_db)
):
    device = db.get(Device, device_id)

    if device is None:
        raise HTTPException(
            status_code=404,
            detail="Device not found"
        )
    ensure_site_access(request, db, device.site_id)

    return serialize_device(device)

@router.patch("/devices/{device_id}")
def update_device_metadata(
    device_id: int,
    payload: DeviceMetadataUpdate,
    request: Request,
    db: Session = Depends(get_db),
):
    device = db.scalar(
        select(Device).where(Device.id == device_id).with_for_update()
    )
    if device is None:
        raise HTTPException(status_code=404, detail="Device not found")
    ensure_site_access(request, db, device.site_id)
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


class DeviceCsvImportRequest(BaseModel):
    csv: str = Field(min_length=1, max_length=1_000_000)


@router.get("/devices/{device_id}/intelligence")
def get_device_intelligence(device_id: int, db: Session = Depends(get_db)):
    device = db.get(Device, device_id)
    if device is None:
        raise HTTPException(status_code=404, detail="Device not found")

    tags = list(
        db.scalars(
            select(DeviceTag.tag).where(DeviceTag.device_id == device_id).order_by(DeviceTag.tag.asc())
        ).all()
    )
    groups = [
        {"id": g.id, "name": g.name}
        for g in db.scalars(
            select(DeviceGroup)
            .join(DeviceGroupMember, DeviceGroupMember.group_id == DeviceGroup.id)
            .where(DeviceGroupMember.device_id == device_id)
            .order_by(DeviceGroup.name.asc())
        ).all()
    ]

    manual_fields = {}
    for field in ("display_name", "category", "site", "location", "floor", "zone", "asset_tag", "notes"):
        val = getattr(device, field, None)
        if val is not None and str(val).strip() != "":
            manual_fields[field] = val

    auto_fields = {
        "ip_address": device.ip_address,
        "mac_address": device.mac_address,
        "hostname": device.hostname,
        "vendor": device.vendor,
        "status": device.status,
        "first_seen": device.first_seen,
        "last_seen": device.last_seen,
    }

    ip_history_count = db.scalar(
        select(func.count(DeviceIpHistory.id)).where(DeviceIpHistory.device_id == device_id)
    ) or 0
    audit_count = db.scalar(
        select(func.count(DeviceAudit.id)).where(DeviceAudit.device_id == device_id)
    ) or 0
    health_count = db.scalar(
        select(func.count(HealthCheck.id)).where(HealthCheck.device_id == device_id)
    ) or 0
    scan_count = db.scalar(
        select(func.count(ScanResult.id)).where(ScanResult.ip_address == device.ip_address)
    ) or 0

    return {
        "device": serialize_device(device),
        "tags": tags,
        "groups": groups,
        "provenance": {
            "auto_fields": auto_fields,
            "manual_fields": manual_fields,
            "manual_override_active": bool(manual_fields),
        },
        "discovery_summary": {
            "ip_history_entries": ip_history_count,
            "audit_entries": audit_count,
            "health_checks": health_count,
            "scan_observations": scan_count,
        },
    }


@router.post("/devices/import-csv")
def import_devices_csv(payload: DeviceCsvImportRequest, db: Session = Depends(get_db)):
    reader = csv.DictReader(io.StringIO(payload.csv.strip()))
    if not reader.fieldnames:
        raise HTTPException(status_code=400, detail="CSV header row is required")

    processed = 0
    updated = 0
    skipped = 0
    not_found: list[str] = []

    editable = ("display_name", "category", "site", "location", "floor", "zone", "asset_tag", "notes")
    for row in reader:
        processed += 1
        if processed > 5000:
            raise HTTPException(status_code=400, detail="CSV import exceeds 5000 rows limit")
        mac = (row.get("mac_address") or "").strip().lower()
        ip = (row.get("ip_address") or "").strip()

        device = None
        if mac:
            device = db.scalar(select(Device).where(func.lower(Device.mac_address) == mac))
        if device is None and ip:
            device = db.scalar(select(Device).where(Device.ip_address == ip))
        if device is None:
            not_found.append(ip or mac or f"row:{processed}")
            skipped += 1
            continue

        changes: dict[str, dict[str, str | None]] = {}
        for field in editable:
            raw_val = row.get(field)
            if raw_val is None:
                continue
            val = raw_val.strip()
            if not val:
                continue
            prev = getattr(device, field, None)
            if prev != val:
                changes[field] = {"before": prev, "after": val}
                setattr(device, field, val)

        raw_tags = (row.get("tags") or "").strip()
        if raw_tags:
            existing_tags = set(
                db.scalars(select(DeviceTag.tag).where(DeviceTag.device_id == device.id)).all()
            )
            for part in raw_tags.replace("|", ";").split(";"):
                t = part.strip()[:64]
                if t and t not in existing_tags:
                    db.add(DeviceTag(device_id=device.id, tag=t))
                    existing_tags.add(t)
                    changes.setdefault("tags_added", {"before": None, "after": t})

        group_name = (row.get("group") or "").strip()[:80]
        if group_name:
            grp = db.scalar(select(DeviceGroup).where(DeviceGroup.name == group_name))
            if grp is None:
                grp = DeviceGroup(name=group_name, description="Created by CSV import")
                db.add(grp)
                db.flush()
            already_member = db.scalar(
                select(DeviceGroupMember.id).where(
                    DeviceGroupMember.group_id == grp.id,
                    DeviceGroupMember.device_id == device.id,
                )
            )
            if already_member is None:
                db.add(DeviceGroupMember(group_id=grp.id, device_id=device.id))
                changes["group_added"] = {"before": None, "after": group_name}

        if changes:
            db.add(DeviceAudit(device_id=device.id, action="csv_import_updated", changes=changes))
            updated += 1
        else:
            skipped += 1

    db.commit()
    return {
        "processed": processed,
        "updated": updated,
        "skipped": skipped,
        "not_found": not_found[:50],
    }
