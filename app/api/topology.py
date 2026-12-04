"""Read-only topology evidence API. No network I/O."""
from datetime import datetime, timezone

from fastapi import APIRouter, Depends, HTTPException, Query
from sqlalchemy import select, func
from sqlalchemy.orm import Session

from app.database import get_db
from app.models.device import Device
from app.models.topology import NetworkInterface, NeighborObservation, CollectionRun

from app.services.topology_graph import project_links

router = APIRouter(prefix="/api", tags=["Network Topology"])


def _require_device(db: Session, device_id: int) -> None:
    if db.get(Device, device_id) is None:
        raise HTTPException(status_code=404, detail="Device not found")


def _fields(row, names: str) -> dict:
    return {name: getattr(row, name) for name in names.split()}


def _page(db: Session, model, condition, limit: int, offset: int):
    total = db.scalar(select(func.count(model.id)).where(condition)) or 0
    rows = db.scalars(
        select(model).where(condition).order_by(model.id.desc()).offset(offset).limit(limit)
    ).all()
    return total, rows


def _neighbor(row: NeighborObservation, now: datetime) -> dict:
    return {
        **_fields(row, "id local_interface_id protocol remote_chassis_id remote_port_id remote_system_name remote_management_address remote_device_id first_seen last_seen expires_at"),
        "stale": row.expires_at <= now,
        "resolved": row.remote_device_id is not None,
    }


@router.get("/devices/{device_id}/interfaces")
def interfaces(
    device_id: int,
    limit: int = Query(default=50, ge=1, le=200),
    offset: int = Query(default=0, ge=0),
    db: Session = Depends(get_db),
):
    _require_device(db, device_id)
    total, rows = _page(db, NetworkInterface, NetworkInterface.device_id == device_id, limit, offset)
    return {"total": total, "limit": limit, "offset": offset, "interfaces": [
        _fields(row, "id device_id collector interface_key name description mac_address admin_status oper_status speed_bps first_seen last_seen")
        for row in rows
    ]}


@router.get("/devices/{device_id}/neighbors")
def neighbors(
    device_id: int,
    limit: int = Query(default=50, ge=1, le=200),
    offset: int = Query(default=0, ge=0),
    db: Session = Depends(get_db),
):
    _require_device(db, device_id)
    condition = NeighborObservation.local_interface_id.in_(
        select(NetworkInterface.id).where(NetworkInterface.device_id == device_id)
    )
    total, rows = _page(db, NeighborObservation, condition, limit, offset)
    now = datetime.now(timezone.utc)
    return {"total": total, "limit": limit, "offset": offset, "neighbors": [_neighbor(row, now) for row in rows]}


@router.get("/devices/{device_id}/collection-runs")
def collection_runs(
    device_id: int,
    limit: int = Query(default=50, ge=1, le=200),
    offset: int = Query(default=0, ge=0),
    db: Session = Depends(get_db),
):
    _require_device(db, device_id)
    total, rows = _page(db, CollectionRun, CollectionRun.device_id == device_id, limit, offset)
    return {"total": total, "limit": limit, "offset": offset, "runs": [
        _fields(row, "id device_id collector started_at finished_at outcome error_code") for row in rows
    ]}


@router.get("/topology")
def topology(
    limit: int = Query(default=100, ge=1, le=200),
    offset: int = Query(default=0, ge=0),
    include_stale: bool = True,
    db: Session = Depends(get_db),
):
    """Page of directed observations, not deduced physical links."""
    now = datetime.now(timezone.utc)
    conditions = [] if include_stale else [NeighborObservation.expires_at > now]
    total = db.scalar(select(func.count(NeighborObservation.id)).where(*conditions)) or 0
    rows = db.execute(
        select(NeighborObservation, NetworkInterface)
        .join(NetworkInterface, NetworkInterface.id == NeighborObservation.local_interface_id)
        .where(*conditions).order_by(NeighborObservation.id.desc()).offset(offset).limit(limit)
    ).all()
    ids = {interface.device_id for _, interface in rows}
    ids.update(row.remote_device_id for row, _ in rows if row.remote_device_id is not None)
    devices = db.scalars(select(Device).where(Device.id.in_(ids)).order_by(Device.id)).all() if ids else []
    return {
        "total": total, "limit": limit, "offset": offset, "observed_at": now,
        "nodes": [
            {**_fields(device, "id ip_address hostname display_name status"), "device_uid": str(device.device_uid)}
            for device in devices
        ],
        "observations": [
            {**_neighbor(row, now), "source_device_id": interface.device_id,
             "source_interface": interface.name, "collector": interface.collector}
            for row, interface in rows
        ],
    }


@router.get("/topology/graph")
def topology_graph(
    limit: int = Query(default=100, ge=1, le=200),
    offset: int = Query(default=0, ge=0),
    include_stale: bool = True,
    db: Session = Depends(get_db),
):
    """Project before pagination so reciprocal evidence spans page boundaries."""
    now = datetime.now(timezone.utc)
    conditions = [] if include_stale else [NeighborObservation.expires_at > now]
    rows = db.execute(
        select(NeighborObservation, NetworkInterface)
        .join(NetworkInterface, NetworkInterface.id == NeighborObservation.local_interface_id)
        .where(*conditions).order_by(NeighborObservation.id)
        .limit(10001)
    ).all()
    if len(rows) > 10000:
        raise HTTPException(status_code=413, detail="Topology evidence exceeds graph projection limit")
    links = project_links(rows, now)
    page = links[offset:offset + limit]
    ids = {link["source_device_id"] for link in page}
    ids.update(link["target_device_id"] for link in page if link["target_device_id"] is not None)
    devices = db.scalars(select(Device).where(Device.id.in_(ids)).order_by(Device.id)).all() if ids else []
    return {
        "total": len(links), "limit": limit, "offset": offset, "observed_at": now,
        "nodes": [
            {**_fields(device, "id ip_address hostname display_name status"), "device_uid": str(device.device_uid)}
            for device in devices
        ],
        "links": page,
    }
