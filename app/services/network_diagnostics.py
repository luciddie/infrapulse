"""Topology-aware network diagnostics: event timeline, dependency analysis, and outage correlation."""

from __future__ import annotations

from datetime import datetime, timedelta, timezone
from uuid import UUID

from sqlalchemy import select
from sqlalchemy.orm import Session

from app.models.device import Device
from app.models.device_event import DeviceEvent
from app.models.diagnostic_run import DiagnosticRun
from app.models.hotel import HotelRoomAssignment
from app.models.incident import Incident
from app.models.topology import NeighborObservation, NetworkInterface


def analyze_topology_diagnostics(
    db: Session,
    *,
    device_uid: UUID | None = None,
    hours: int = 24,
    limit: int = 50,
) -> dict:
    now = datetime.now(timezone.utc)
    since = now - timedelta(hours=hours)

    devices = list(db.scalars(select(Device)))
    dev_by_id = {d.id: d for d in devices}
    dev_by_uid = {d.device_uid: d for d in devices if d.device_uid is not None}

    target_dev = dev_by_uid.get(device_uid) if device_uid is not None else None

    # 1. Observed L2/topology dependencies from NeighborObservation + NetworkInterface + HotelRoomAssignment
    interfaces = {i.id: i for i in db.scalars(select(NetworkInterface))}
    neighbors = list(db.scalars(select(NeighborObservation)))
    assignments = list(
        db.scalars(
            select(HotelRoomAssignment).where(
                HotelRoomAssignment.device_id.is_not(None),
                HotelRoomAssignment.switch_ip.is_not(None),
            )
        )
    )
    dev_by_ip = {d.ip_address: d for d in devices}

    dependencies: list[dict] = []
    upstream_map: dict[int, list[int]] = {}
    downstream_map: dict[int, list[int]] = {}

    for obs in neighbors:
        local_iface = interfaces.get(obs.local_interface_id)
        local_dev = dev_by_id.get(local_iface.device_id) if local_iface else None
        remote_dev = dev_by_id.get(obs.remote_device_id) if obs.remote_device_id else None
        if local_dev and remote_dev:
            downstream_map.setdefault(local_dev.id, []).append(remote_dev.id)
            upstream_map.setdefault(remote_dev.id, []).append(local_dev.id)
        if target_dev is None or (
            (local_dev and local_dev.id == target_dev.id)
            or (remote_dev and remote_dev.id == target_dev.id)
        ):
            dependencies.append(
                {
                    "upstream_ip": local_dev.ip_address if local_dev else (local_iface.name if local_iface else str(obs.local_interface_id)),
                    "upstream_hostname": local_dev.hostname if local_dev else None,
                    "upstream_status": local_dev.status if local_dev else "unknown",
                    "downstream_ip": remote_dev.ip_address if remote_dev else (obs.remote_management_address or obs.remote_system_name or obs.remote_chassis_id),
                    "downstream_hostname": remote_dev.hostname if remote_dev else obs.remote_system_name,
                    "downstream_status": remote_dev.status if remote_dev else "unknown",
                    "port": local_iface.name if local_iface else obs.remote_port_id,
                    "protocol": obs.protocol,
                    "confirmed": remote_dev is not None,
                    "last_seen": obs.last_seen.isoformat() if obs.last_seen else None,
                }
            )

    for assign in assignments:
        ep = dev_by_id.get(assign.device_id)
        sw = dev_by_ip.get(assign.switch_ip)
        if ep is None:
            continue
        if sw is not None:
            downstream_map.setdefault(sw.id, []).append(ep.id)
            upstream_map.setdefault(ep.id, []).append(sw.id)
        if target_dev is None or (ep.id == target_dev.id) or (sw and sw.id == target_dev.id):
            dependencies.append(
                {
                    "upstream_ip": assign.switch_ip,
                    "upstream_hostname": sw.hostname if sw else None,
                    "upstream_status": sw.status if sw else "unknown",
                    "downstream_ip": ep.ip_address,
                    "downstream_hostname": ep.hostname,
                    "downstream_status": ep.status,
                    "port": assign.switch_port or "-",
                    "protocol": assign.source,
                    "confirmed": assign.verified_at is not None,
                    "last_seen": (assign.verified_at or assign.updated_at).isoformat() if (assign.verified_at or assign.updated_at) else None,
                }
            )

    # 2. Correlate open incidents against observed topology
    open_incidents = list(db.scalars(select(Incident).where(Incident.status == "open")))
    open_by_dev = {inc.device_id: inc for inc in open_incidents}

    correlations: list[dict] = []
    for inc in open_incidents:
        dev = dev_by_id.get(inc.device_id)
        if dev is None:
            continue
        if target_dev is not None and dev.id != target_dev.id:
            continue
        ups = upstream_map.get(dev.id, [])
        downs = downstream_map.get(dev.id, [])
        offline_ups = [
            dev_by_id[uid]
            for uid in ups
            if uid in dev_by_id and (uid in open_by_dev or dev_by_id[uid].status == "offline")
        ]
        affected_downs = [
            dev_by_id[did]
            for did in downs
            if did in dev_by_id and (did in open_by_dev or dev_by_id[did].status == "offline")
        ]
        evidence: list[str] = [f"Open {inc.severity} incident #{inc.id}: {inc.reason}"]
        limitations: list[str] = []

        if offline_ups:
            up_names = ", ".join(u.hostname or u.ip_address for u in offline_ups)
            hypothesis = f"Likely downstream impact of upstream outage ({up_names})"
            confidence = "high"
            evidence.append(f"Confirmed upstream dependency offline/in-incident: {up_names}")
        elif affected_downs:
            dn_names = ", ".join(d.hostname or d.ip_address for d in affected_downs[:5])
            hypothesis = f"Potential root-cause outage affecting {len(affected_downs)} downstream device(s)"
            confidence = "high"
            evidence.append(f"Downstream devices also offline/impacted: {dn_names}")
        elif ups:
            up_names = ", ".join(dev_by_id[u].hostname or dev_by_id[u].ip_address for u in ups if u in dev_by_id)
            hypothesis = f"Isolated endpoint issue; upstream ({up_names}) remains online"
            confidence = "medium"
            evidence.append(f"Upstream dependency {up_names} is online")
        else:
            hypothesis = "No confirmed topology links for this device"
            confidence = "low"
            limitations.append("No LLDP/CDP/FDB neighbor observations link this device to an upstream switch")

        correlations.append(
            {
                "incident_id": inc.id,
                "device_id": dev.id,
                "ip_address": dev.ip_address,
                "hostname": dev.hostname,
                "severity": inc.severity,
                "hypothesis": hypothesis,
                "confidence": confidence,
                "evidence": evidence,
                "limitations": limitations,
            }
        )

    # 3. Chronological event & diagnostic timeline
    ev_stmt = (
        select(DeviceEvent)
        .where(DeviceEvent.created_at >= since)
        .order_by(DeviceEvent.created_at.desc())
        .limit(limit)
    )
    if target_dev is not None:
        ev_stmt = ev_stmt.where(DeviceEvent.device_id == target_dev.id)
    events = list(db.scalars(ev_stmt))

    inc_stmt = (
        select(Incident)
        .where(Incident.started_at >= since)
        .order_by(Incident.started_at.desc())
        .limit(limit)
    )
    if target_dev is not None:
        inc_stmt = inc_stmt.where(Incident.device_id == target_dev.id)
    recent_incidents = list(db.scalars(inc_stmt))

    diag_stmt = (
        select(DiagnosticRun)
        .where(DiagnosticRun.created_at >= since)
        .order_by(DiagnosticRun.created_at.desc())
        .limit(20)
    )
    if target_dev is not None and target_dev.device_uid is not None:
        diag_stmt = diag_stmt.where(DiagnosticRun.device_uid == target_dev.device_uid)
    diag_runs = list(db.scalars(diag_stmt))

    timeline: list[dict] = []
    for ev in events:
        d = dev_by_id.get(ev.device_id)
        timeline.append(
            {
                "timestamp": ev.created_at.isoformat() if ev.created_at else None,
                "kind": "event",
                "title": ev.event_type.replace("_", " "),
                "device": (d.hostname or d.ip_address) if d else f"Device #{ev.device_id}",
                "source": ev.source,
                "details": ev.details or {},
            }
        )
    for inc in recent_incidents:
        d = dev_by_id.get(inc.device_id)
        timeline.append(
            {
                "timestamp": inc.started_at.isoformat() if inc.started_at else None,
                "kind": "incident",
                "title": f"Incident {inc.status} ({inc.severity})",
                "device": (d.hostname or d.ip_address) if d else f"Device #{inc.device_id}",
                "source": "incident_manager",
                "details": {"reason": inc.reason, "incident_id": inc.id},
            }
        )
    for run in diag_runs:
        d = dev_by_uid.get(run.device_uid)
        timeline.append(
            {
                "timestamp": run.created_at.isoformat() if run.created_at else None,
                "kind": "diagnostic_run",
                "title": f"Saved {run.kind} snapshot",
                "device": (d.hostname or d.ip_address) if d else str(run.device_uid),
                "source": "diagnostics",
                "details": {"run_uid": str(run.run_uid)},
            }
        )
    timeline.sort(key=lambda item: item["timestamp"] or "", reverse=True)
    timeline = timeline[:limit]

    global_limitations: list[str] = []
    if not dependencies:
        global_limitations.append("No confirmed L2/neighbor links recorded in topology observations.")
    if not timeline:
        global_limitations.append(f"No network events or incidents recorded in the last {hours}h.")

    return {
        "generated_at": now.isoformat(),
        "window_hours": hours,
        "scope_device_uid": str(device_uid) if device_uid else None,
        "dependencies_count": len(dependencies),
        "dependencies": dependencies[:limit],
        "correlations": correlations,
        "timeline": timeline,
        "limitations": global_limitations,
    }
