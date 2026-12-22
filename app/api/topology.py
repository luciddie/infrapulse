"""Read-only topology evidence API. No network I/O."""
from dataclasses import asdict
from datetime import datetime, timedelta, timezone

from fastapi import APIRouter, Depends, HTTPException, Query, Request
from sqlalchemy import select, func
from sqlalchemy.orm import Session

from app.database import get_db
from app.models.device import Device
from app.security import ensure_site_access, get_allowed_site_ids
from app.models.interface_sample import InterfaceSample
from app.services.traffic_rates import TrafficRates, calculate_rates
from app.services.port_events import detect_transition, flap_count, port_events
from app.models.topology import NetworkInterface, NeighborObservation, CollectionRun

from app.services.advanced_topology import GroupByMode, TopologyLayer, build_layered_topology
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
@router.get("/topology")
def topology_graph(
    request: Request,
    limit: int = Query(default=100, ge=1, le=200),
    offset: int = Query(default=0, ge=0),
    include_stale: bool = True,
    site_id: int | None = Query(default=None, ge=1),
    db: Session = Depends(get_db),
):
    """Project before pagination so reciprocal evidence spans page boundaries."""
    allowed = get_allowed_site_ids(request, db)
    if site_id is not None:
        ensure_site_access(request, db, site_id)
    now = datetime.now(timezone.utc)
    conditions = [] if include_stale else [NeighborObservation.expires_at > now]
    stmt = (
        select(NeighborObservation, NetworkInterface)
        .join(NetworkInterface, NetworkInterface.id == NeighborObservation.local_interface_id)
        .join(Device, Device.id == NetworkInterface.device_id)
    )
    if site_id is not None:
        conditions.append(Device.site_id == site_id)
    if allowed is not None:
        conditions.append(Device.site_id.in_(allowed))
    rows = db.execute(
        stmt.where(*conditions).order_by(NeighborObservation.id).limit(10001)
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


_COUNTER_FIELDS = "rx_bytes tx_bytes rx_errors tx_errors rx_discards tx_discards"
_SAMPLE_FIELDS = "id interface_id collected_at interface_name mac_address admin_status oper_status speed_bps uptime_ticks counter_discontinuity"


@router.get("/interfaces/{interface_id}/history")
def interface_history(
    interface_id: int,
    limit: int = Query(default=50, ge=1, le=200),
    offset: int = Query(default=0, ge=0),
    db: Session = Depends(get_db),
):
    """Newest first; include one predecessor for rates at page boundaries."""
    interface = db.get(NetworkInterface, interface_id)
    if interface is None:
        raise HTTPException(status_code=404, detail="Interface not found")
    condition = InterfaceSample.interface_id == interface_id
    total = db.scalar(select(func.count(InterfaceSample.id)).where(condition)) or 0
    rows = db.scalars(
        select(InterfaceSample).where(condition)
        .order_by(InterfaceSample.collected_at.desc()).offset(offset).limit(limit + 1)
    ).all()
    samples = []
    for index, row in enumerate(rows[:limit]):
        previous = rows[index + 1] if index + 1 < len(rows) else None
        rates = calculate_rates(previous, row) if previous is not None else TrafficRates(quality="no_baseline")
        event = detect_transition(previous, row) if previous is not None else None
        samples.append({
            **_fields(row, _SAMPLE_FIELDS),
            **{name: str(int(value)) if value is not None else None
               for name, value in _fields(row, _COUNTER_FIELDS).items()},
            "rates": asdict(rates),
            "event": asdict(event) if event is not None else None,
        })
    return {
        "interface": _fields(interface, "id device_id collector interface_key name admin_status oper_status speed_bps last_seen"),
        "total": total, "limit": limit, "offset": offset, "samples": samples,
    }


@router.get("/interfaces/{interface_id}/port-events")
def interface_port_events(
    interface_id: int,
    window_seconds: int = Query(default=600, ge=1, le=86400),
    db: Session = Depends(get_db),
):
    """Bounded recent transitions; reject oversize windows rather than undercount."""
    if db.get(NetworkInterface, interface_id) is None:
        raise HTTPException(status_code=404, detail="Interface not found")
    now = datetime.now(timezone.utc)
    cutoff = now - timedelta(seconds=window_seconds)
    condition = InterfaceSample.interface_id == interface_id
    rows = db.scalars(
        select(InterfaceSample).where(
            condition, InterfaceSample.collected_at > cutoff,
            InterfaceSample.collected_at <= now,
        ).order_by(InterfaceSample.collected_at).limit(10001)
    ).all()
    if len(rows) > 10000:
        raise HTTPException(status_code=413, detail="Too many samples; narrow event window")
    baseline = db.scalar(
        select(InterfaceSample).where(condition, InterfaceSample.collected_at <= cutoff)
        .order_by(InterfaceSample.collected_at.desc()).limit(1)
    )
    events = port_events(([baseline] if baseline is not None else []) + rows)
    return {
        "interface_id": interface_id, "observed_at": now, "window_seconds": window_seconds,
        "sample_count": len(rows),
        "transition_count": flap_count(events, interface_id=interface_id, as_of=now, window_seconds=window_seconds),
        "events": [asdict(event) for event in reversed(events)],
    }


@router.get("/topology/layers")
def topology_layers(
    request: Request,
    layer: TopologyLayer = Query(default="physical"),
    group_by: GroupByMode = Query(default="subnet"),
    site_id: int | None = Query(default=None, ge=1),
    search: str = Query(default="", max_length=120),
    focus_device_id: int | None = Query(default=None, ge=1),
    expanded_groups: str = Query(default=""),
    max_nodes: int = Query(default=120, ge=20, le=500),
    include_stale: bool = Query(default=False),
    db: Session = Depends(get_db),
):
    allowed = get_allowed_site_ids(request, db)
    if site_id is not None:
        ensure_site_access(request, db, site_id)
    expanded = {g.strip() for g in expanded_groups.split(",") if g.strip()}
    return build_layered_topology(
        db,
        layer=layer,
        group_by=group_by,
        site_id=site_id,
        allowed_site_ids=allowed,
        search=search,
        focus_device_id=focus_device_id,
        expanded_groups=expanded,
        max_nodes=max_nodes,
        include_stale=include_stale,
    )


@router.get("/topology/export")
def export_topology_json(
    request: Request,
    layer: TopologyLayer = Query(default="physical"),
    group_by: GroupByMode = Query(default="subnet"),
    site_id: int | None = Query(default=None, ge=1),
    db: Session = Depends(get_db),
):
    allowed = get_allowed_site_ids(request, db)
    if site_id is not None:
        ensure_site_access(request, db, site_id)
    return build_layered_topology(
        db,
        layer=layer,
        group_by=group_by,
        site_id=site_id,
        allowed_site_ids=allowed,
        max_nodes=500,
    )
