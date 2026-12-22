from datetime import datetime, timezone
from typing import Literal

from fastapi import APIRouter, Depends, HTTPException, Query, Request
from pydantic import BaseModel, Field
from sqlalchemy import func, select
from sqlalchemy.orm import Session

from app.database import get_db
from app.models.device import Device
from app.models.incident import Incident, IncidentHistory
from app.models.topology import NeighborObservation, NetworkInterface
from app.security import ensure_site_access, get_allowed_site_ids
from app.repositories.incidents import (
    acknowledge_incident,
    list_incidents,
    resolve_incident,
)


router = APIRouter(
    prefix="/api",
    tags=["Incidents"],
)


class IncidentOperatorAction(BaseModel):
    note: str | None = Field(default=None, max_length=1000)


def _actor_from_request(request: Request) -> str:
    auth_user = getattr(request.state, "auth_user", None)
    if isinstance(auth_user, dict) and auth_user.get("username"):
        return str(auth_user["username"])
    return "operator"


def _subnet_24(ip: str | None) -> str:
    if not ip:
        return "unknown"
    parts = ip.split(".")
    return f"{parts[0]}.{parts[1]}.{parts[2]}.0/24" if len(parts) == 4 else "unknown"


def serialize_incident(incident: Incident, device: Device | None = None) -> dict:
    end_time = incident.resolved_at or datetime.now(timezone.utc)
    duration = (end_time - incident.started_at).total_seconds()
    return {
        "id": incident.id,
        "device_id": incident.device_id,
        "ip_address": device.ip_address if device is not None else None,
        "hostname": device.hostname if device is not None else None,
        "category": device.category if device is not None else None,
        "status": incident.status,
        "severity": incident.severity,
        "reason": incident.reason,
        "started_at": incident.started_at,
        "resolved_at": incident.resolved_at,
        "acknowledged_at": incident.acknowledged_at,
        "acknowledged_by": incident.acknowledged_by,
        "operator_notes": incident.operator_notes,
        "suppressed_by_maintenance": bool(incident.suppressed_by_maintenance),
        "correlation_group": incident.correlation_group,
        "duration_seconds": round(duration, 2),
    }


@router.get("/incidents")
def get_incidents(
    request: Request,
    status: Literal["open", "resolved"] | None = None,
    severity: Literal["critical", "warning", "info"] | None = None,
    acknowledged: bool | None = None,
    site_id: int | None = Query(default=None, ge=1),
    q: str | None = Query(default=None, max_length=120),
    limit: int = Query(default=100, ge=1, le=500),
    offset: int = Query(default=0, ge=0),
    db: Session = Depends(get_db),
):
    allowed = get_allowed_site_ids(request, db)
    if site_id is not None:
        ensure_site_access(request, db, site_id)
    stmt_list = select(Incident)
    if status is not None:
        stmt_list = stmt_list.where(Incident.status == status)
    if severity is not None:
        stmt_list = stmt_list.where(Incident.severity == severity)
    if acknowledged is True:
        stmt_list = stmt_list.where(Incident.acknowledged_at.is_not(None))
    elif acknowledged is False:
        stmt_list = stmt_list.where(Incident.acknowledged_at.is_(None))
    if site_id is not None:
        stmt_list = stmt_list.where(Incident.site_id == site_id)
    if allowed is not None:
        stmt_list = stmt_list.where(Incident.site_id.in_(allowed))
    if q is not None and q.strip():
        pattern = f"%{q.strip()}%"
        stmt_list = stmt_list.join(Device, Device.id == Incident.device_id).where(
            Incident.reason.ilike(pattern)
            | Device.ip_address.ilike(pattern)
            | Device.hostname.ilike(pattern)
        )
    incidents = list(
        db.scalars(
            stmt_list.order_by(Incident.started_at.desc(), Incident.id.desc())
            .limit(limit)
            .offset(offset)
        ).all()
    )

    stmt = select(func.count(Incident.id))
    if status is not None:
        stmt = stmt.where(Incident.status == status)
    if severity is not None:
        stmt = stmt.where(Incident.severity == severity)
    if acknowledged is True:
        stmt = stmt.where(Incident.acknowledged_at.is_not(None))
    elif acknowledged is False:
        stmt = stmt.where(Incident.acknowledged_at.is_(None))
    if site_id is not None:
        stmt = stmt.where(Incident.site_id == site_id)
    if allowed is not None:
        stmt = stmt.where(Incident.site_id.in_(allowed))
    if q is not None and q.strip():
        pattern = f"%{q.strip()}%"
        stmt = stmt.join(Device, Device.id == Incident.device_id).where(
            Incident.reason.ilike(pattern)
            | Device.ip_address.ilike(pattern)
            | Device.hostname.ilike(pattern)
        )

    dev_ids = {i.device_id for i in incidents}
    dev_map = (
        {d.id: d for d in db.scalars(select(Device).where(Device.id.in_(dev_ids))).all()}
        if dev_ids
        else {}
    )

    return {
        "total": db.scalar(stmt) or 0,
        "limit": limit,
        "offset": offset,
        "incidents": [serialize_incident(inc, dev_map.get(inc.device_id)) for inc in incidents],
    }


@router.get("/incidents/summary")
def get_incident_summary(db: Session = Depends(get_db)):
    total = db.scalar(select(func.count(Incident.id))) or 0
    opened = db.scalar(select(func.count(Incident.id)).where(Incident.status == "open")) or 0
    resolved = db.scalar(select(func.count(Incident.id)).where(Incident.status == "resolved")) or 0
    critical_open = (
        db.scalar(
            select(func.count(Incident.id)).where(
                Incident.status == "open",
                Incident.severity == "critical",
            )
        )
        or 0
    )
    acknowledged_open = (
        db.scalar(
            select(func.count(Incident.id)).where(
                Incident.status == "open",
                Incident.acknowledged_at.is_not(None),
            )
        )
        or 0
    )
    suppressed_open = (
        db.scalar(
            select(func.count(Incident.id)).where(
                Incident.status == "open",
                Incident.suppressed_by_maintenance.is_(True),
            )
        )
        or 0
    )

    return {
        "total_incidents": total,
        "open_incidents": opened,
        "resolved_incidents": resolved,
        "critical_open": critical_open,
        "acknowledged_open": acknowledged_open,
        "suppressed_open": suppressed_open,
    }


@router.get("/incidents/correlated")
def get_correlated_incidents(db: Session = Depends(get_db)):
    """Group concurrent open incidents by confirmed L2 upstream or /24 subnet proximity."""
    open_incidents = list(
        db.scalars(
            select(Incident).where(Incident.status == "open").order_by(Incident.started_at.desc())
        ).all()
    )
    if not open_incidents:
        return {"groups": [], "total_open": 0}

    dev_ids = {i.device_id for i in open_incidents}
    devices = {d.id: d for d in db.scalars(select(Device).where(Device.id.in_(dev_ids))).all()}

    # Build L2 upstream mapping from NeighborObservation where available
    upstream_by_device: dict[int, int] = {}
    iface_rows = db.execute(select(NetworkInterface.id, NetworkInterface.device_id)).all()
    iface_to_dev = {row[0]: row[1] for row in iface_rows}
    if iface_to_dev:
        obs_rows = db.scalars(
            select(NeighborObservation).where(NeighborObservation.remote_device_id.in_(dev_ids))
        ).all()
        for obs in obs_rows:
            parent_dev = iface_to_dev.get(obs.local_interface_id)
            if parent_dev and obs.remote_device_id and parent_dev != obs.remote_device_id:
                upstream_by_device[obs.remote_device_id] = parent_dev

    buckets: dict[str, list[Incident]] = {}
    for inc in open_incidents:
        parent_id = upstream_by_device.get(inc.device_id)
        if parent_id is not None:
            key = f"l2-parent:{parent_id}"
        else:
            dev = devices.get(inc.device_id)
            key = f"subnet:{_subnet_24(dev.ip_address if dev else None)}"
        buckets.setdefault(key, []).append(inc)

    groups = []
    for key, incs in buckets.items():
        evidence = []
        limitations = []
        if key.startswith("l2-parent:"):
            parent_id = int(key.split(":", 1)[1])
            parent_open = any(i.device_id == parent_id for i in open_incidents)
            parent_dev = db.get(Device, parent_id)
            parent_label = (
                f"{parent_dev.hostname} ({parent_dev.ip_address})"
                if parent_dev and parent_dev.hostname
                else f"device #{parent_id}"
            )
            if parent_open:
                confidence = "high"
                probable_cause = f"Upstream device {parent_label} is also down"
                evidence.append(f"Confirmed L2 neighbor dependency on {parent_label}")
                evidence.append(f"{len(incs)} downstream device(s) have open incidents")
            else:
                confidence = "medium"
                probable_cause = f"Shared L2 uplink via {parent_label}"
                evidence.append(f"{len(incs)} device(s) share confirmed L2 neighbor {parent_label}")
                limitations.append("upstream_device_has_no_open_incident")
        else:
            subnet = key.split(":", 1)[1]
            if len(incs) >= 2:
                times = [i.started_at for i in incs if i.started_at is not None]
                span = (max(times) - min(times)).total_seconds() if len(times) >= 2 else 0.0
                if span <= 300:
                    confidence = "medium"
                    probable_cause = f"Concurrent outage in {subnet} ({len(incs)} devices within {int(span)}s)"
                    evidence.append(f"{len(incs)} devices in {subnet} failed within {int(span)}s")
                else:
                    confidence = "low"
                    probable_cause = f"Multiple incidents in {subnet} (spread over {int(span)}s)"
                    evidence.append(f"{len(incs)} devices in {subnet} have open incidents")
            else:
                confidence = "low"
                probable_cause = f"Isolated device incident in {subnet}"
                evidence.append("Single device failure in subnet")
            limitations.append("l2_topology_unconfirmed")

        groups.append({
            "group_id": key,
            "probable_cause": probable_cause,
            "confidence": confidence,
            "incident_count": len(incs),
            "incident_ids": [i.id for i in incs],
            "affected_devices": [
                {
                    "device_id": i.device_id,
                    "ip_address": devices[i.device_id].ip_address if i.device_id in devices else None,
                    "hostname": devices[i.device_id].hostname if i.device_id in devices else None,
                    "severity": i.severity,
                }
                for i in incs
            ],
            "evidence": evidence,
            "limitations": limitations,
        })

    groups.sort(key=lambda g: ({"high": 0, "medium": 1, "low": 2}[g["confidence"]], -g["incident_count"]))
    return {"groups": groups, "total_open": len(open_incidents)}


@router.get("/incidents/{incident_id}")
def get_incident(incident_id: int, db: Session = Depends(get_db)):
    incident = db.get(Incident, incident_id)
    if incident is None:
        raise HTTPException(status_code=404, detail="Incident not found")
    ensure_site_access(request, db, incident.site_id)
    device = db.get(Device, incident.device_id)
    return serialize_incident(incident, device)


@router.get("/incidents/{incident_id}/history")
def get_incident_history(incident_id: int, db: Session = Depends(get_db)):
    if db.get(Incident, incident_id) is None:
        raise HTTPException(status_code=404, detail="Incident not found")
    rows = list(
        db.scalars(
            select(IncidentHistory)
            .where(IncidentHistory.incident_id == incident_id)
            .order_by(IncidentHistory.created_at.asc(), IncidentHistory.id.asc())
        ).all()
    )
    return {
        "incident_id": incident_id,
        "history": [
            {
                "id": r.id,
                "action": r.action,
                "actor": r.actor,
                "details": r.details,
                "created_at": r.created_at,
            }
            for r in rows
        ],
    }


@router.post("/incidents/{incident_id}/acknowledge")
def post_acknowledge_incident(
    incident_id: int,
    request: Request,
    payload: IncidentOperatorAction | None = None,
    db: Session = Depends(get_db),
):
    incident = db.get(Incident, incident_id)
    if incident is None:
        raise HTTPException(status_code=404, detail="Incident not found")
    ensure_site_access(request, db, incident.site_id)
    actor = _actor_from_request(request)
    acknowledge_incident(
        db,
        incident,
        actor=actor,
        note=payload.note if payload else None,
    )
    db.commit()
    db.refresh(incident)
    device = db.get(Device, incident.device_id)
    return {"incident": serialize_incident(incident, device)}


@router.post("/incidents/{incident_id}/resolve")
def post_resolve_incident(
    incident_id: int,
    request: Request,
    payload: IncidentOperatorAction | None = None,
    db: Session = Depends(get_db),
):
    incident = db.get(Incident, incident_id)
    if incident is None:
        raise HTTPException(status_code=404, detail="Incident not found")
    ensure_site_access(request, db, incident.site_id)
    if incident.status == "resolved":
        device = db.get(Device, incident.device_id)
        return {"incident": serialize_incident(incident, device)}
    actor = _actor_from_request(request)
    resolve_incident(
        db,
        incident,
        actor=actor,
        note=payload.note if payload else None,
    )
    db.commit()
    db.refresh(incident)
    device = db.get(Device, incident.device_id)
    return {"incident": serialize_incident(incident, device)}
