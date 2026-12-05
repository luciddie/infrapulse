"""Read-only operational VLAN evidence. No network I/O or archive decryption."""
from datetime import datetime, timedelta, timezone
from typing import Literal
from uuid import UUID

from fastapi import APIRouter, Depends, HTTPException, Query, Response
from sqlalchemy import select, func
from sqlalchemy.orm import Session, undefer

from app.config import settings
from app.database import get_db
from app.models.device import Device
from app.models.vlan_inventory import VlanInventoryRecord as Record
from app.services.routeros.vlan_inventory import RESOURCES, SCHEMA_VERSION
from app.services.vlan_intelligence import analyze_inventory

router = APIRouter(prefix="/api/vlan-inventory", tags=["VLAN Intelligence"])
Section = Literal["domains", "memberships", "findings", "bridges", "ports", "logical_interfaces", "interfaces"]
# A fixed display threshold, not a guarantee of collection frequency.
STALE_AFTER = timedelta(hours=1)


def protect(response):
    if not settings.api_auth_enabled:
        raise HTTPException(403, "VLAN inventory requires API authentication")
    response.headers["Cache-Control"] = "no-store"


def metadata(row, ip, now):
    valid = row.observation_ip == ip and row.observed_finished_at is not None
    age = (now - row.observed_finished_at).total_seconds() if valid else None
    fresh = valid and 0 <= age < STALE_AFTER.total_seconds()
    attempt_matches = row.expected_ip == ip
    return {
        "device_uid": row.device_uid, "ip_address": ip,
        "attempt_uid": row.attempt_uid if attempt_matches else None,
        "outcome": row.outcome if attempt_matches else "identity_changed",
        "error_code": row.error_code if attempt_matches else "identity_changed",
        "attempt_started_at": row.attempt_started_at if attempt_matches else None,
        "attempt_finished_at": row.attempt_finished_at if attempt_matches else None,
        "attempt_overdue": bool(attempt_matches and row.outcome == "running"
                                and now - row.attempt_started_at >= timedelta(minutes=10)),
        "observed_started_at": row.observed_started_at if valid else None,
        "observed_finished_at": row.observed_finished_at if valid else None,
        "freshness": "fresh" if fresh else "stale" if valid else "no_data",
        "age_seconds": max(0, int(age)) if age is not None else None,
        "freshness_threshold_seconds": int(STALE_AFTER.total_seconds()),
    }


@router.get("")
def devices(response: Response, device_uid: UUID | None = None,
            limit: int = Query(50, ge=1, le=200),
            offset: int = Query(0, ge=0, le=1000000), db: Session = Depends(get_db)):
    protect(response)
    stmt = select(Record, Device.ip_address).join(Device, Device.device_uid == Record.device_uid)
    if device_uid is not None:
        stmt = stmt.where(Record.device_uid == device_uid)
    total = db.scalar(select(func.count()).select_from(
        stmt.with_only_columns(Record.device_uid).subquery())) or 0
    now = datetime.now(timezone.utc)
    rows = db.execute(stmt.order_by(Record.device_uid).offset(offset).limit(limit))
    return {"total": total, "limit": limit, "offset": offset,
            "devices": [metadata(row, ip, now) for row, ip in rows]}


def load_observation(db, device_uid):
    # Read identity and projection in a single SQL statement to avoid mixing revisions.
    result = db.execute(select(Record, Device.ip_address)
        .join(Device, Device.device_uid == Record.device_uid)
        .where(Record.device_uid == device_uid)
        .options(undefer(Record.projection))).one_or_none()
    if result is None:
        raise HTTPException(404, "VLAN inventory not found")
    row, ip = result
    meta = metadata(row, ip, datetime.now(timezone.utc))
    if meta["freshness"] == "no_data":
        return meta, None
    if not row.projection or row.projection.get("schema_version") != SCHEMA_VERSION:
        raise HTTPException(409, "Unsupported VLAN observation")
    return meta, row.projection


@router.get("/{device_uid}/summary")
def summary(device_uid: UUID, response: Response, db: Session = Depends(get_db)):
    protect(response)
    meta, projection = load_observation(db, device_uid)
    if projection is None:
        return {"observation": meta, "counts": None}
    analysis = analyze_inventory(projection)
    resources = projection["resources"]
    return {"observation": meta, "counts": {
        "domains": len(analysis["domains"]),
        "memberships": len(analysis["memberships"]),
        "findings": len(analysis["findings"]),
        "bridges": len(resources[RESOURCES[1]]),
        "ports": len(resources[RESOURCES[2]]),
        "logical_interfaces": len(resources[RESOURCES[4]]),
        "interfaces": len(resources[RESOURCES[0]]),
    }}


@router.get("/{device_uid}/{section}")
def evidence(device_uid: UUID, section: Section, response: Response,
             bridge: str | None = Query(None, min_length=1, max_length=255),
             vlan_id: int | None = Query(None, ge=1, le=4094),
             limit: int = Query(50, ge=1, le=200),
             offset: int = Query(0, ge=0, le=1000000),
             db: Session = Depends(get_db)):
    protect(response)
    if bridge is not None and not bridge.isprintable():
        raise HTTPException(422, "Invalid bridge filter")
    meta, projection = load_observation(db, device_uid)
    rows = []
    if projection is not None:
        if section in ("domains", "memberships", "findings"):
            rows = analyze_inventory(projection)[section]
        else:
            resources = projection["resources"]
            rows = resources[dict(interfaces=RESOURCES[0], bridges=RESOURCES[1],
                                  ports=RESOURCES[2], logical_interfaces=RESOURCES[4])[section]]
        if bridge is not None:
            rows = [r for r in rows if r.get("bridge", r.get("name") if section == "bridges" else None) == bridge]
        if vlan_id is not None:
            rows = [r for r in rows if r.get("vlan_id", r.get("pvid") if section == "ports" else None) == vlan_id]
    return {"observation": meta, "total": len(rows), "limit": limit,
            "offset": offset, "items": rows[offset:offset + limit]}
