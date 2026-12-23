"""Phase 3A Root Cause Analysis Engine: multi-hop dependency traversal, blast radius, and cross-signal correlation."""

from __future__ import annotations

from collections import deque
from datetime import datetime, timedelta, timezone
import ipaddress
import os
import threading
import time
from types import SimpleNamespace
from typing import Any

from sqlalchemy import select
from sqlalchemy.orm import Session

from app.models.device import Device
from app.models.hotel import HotelRoomAssignment
from app.models.incident import Incident
from app.models.infrastructure_change import InfrastructureChange
from app.models.port_alert import PortAlertRuleRecord, PortIncident
from app.models.service import Service
from app.models.service_incident import ServiceIncident
from app.models.topology import NeighborObservation, NetworkInterface


def _subnet_of(ip_str: str | None) -> str | None:
    if not ip_str:
        return None
    try:
        net = ipaddress.ip_network(f"{ip_str}/24", strict=False)
        return str(net)
    except ValueError:
        return None


def _classify_bucket(dev: Device) -> str:
    cat = (dev.category or "").lower()
    if "switch" in cat:
        return "switches"
    if "ap" in cat or "access_point" in cat or "wifi" in cat:
        return "access_points"
    if "phone" in cat or "voip" in cat:
        return "ip_phones"
    return "other"


def _dev_label(dev: Any) -> str:
    return dev.hostname or dev.ip_address


_RCA_CACHE_LOCK = threading.Lock()
_RCA_CACHE: dict[tuple[Any, ...], tuple[float, dict[str, Any]]] = {}
_RCA_INFLIGHT: dict[tuple[Any, ...], threading.Lock] = {}
_RCA_CACHE_TTL_SEC = 3.0


def invalidate_rca_cache() -> None:
    with _RCA_CACHE_LOCK:
        _RCA_CACHE.clear()


def _site_filter(model_site_col, site_id: int | None, allowed_site_ids: set[int] | None):
    clauses = []
    if site_id is not None:
        clauses.append(model_site_col == site_id)
    elif allowed_site_ids is not None:
        clauses.append(model_site_col.in_(allowed_site_ids))
    return clauses


def analyze_root_causes(
    db: Session,
    *,
    site_id: int | None = None,
    allowed_site_ids: set[int] | None = None,
    hours: int = 24,
    include_stale: bool = False,
    emit_events: bool = False,
    now: datetime | None = None,
) -> dict[str, Any]:
    """Run deterministic, site-isolated multi-hop Root Cause Analysis on recorded evidence."""
    use_cache = (now is None) and (not emit_events) and (not os.environ.get("PYTEST_CURRENT_TEST"))
    cache_key = (
        site_id,
        tuple(sorted(allowed_site_ids)) if allowed_site_ids is not None else None,
        hours,
        include_stale,
    )
    if use_cache:
        now_mono = time.monotonic()
        with _RCA_CACHE_LOCK:
            hit = _RCA_CACHE.get(cache_key)
            if hit is not None and (now_mono - hit[0]) < _RCA_CACHE_TTL_SEC:
                return hit[1]
            if len(_RCA_INFLIGHT) >= 256:
                stale_keys = [k for k, lk in _RCA_INFLIGHT.items() if not lk.locked() and k != cache_key]
                for k in stale_keys[:128]:
                    _RCA_INFLIGHT.pop(k, None)
            inflight_lock = _RCA_INFLIGHT.setdefault(cache_key, threading.Lock())
        inflight_lock.acquire()
        try:
            now_mono = time.monotonic()
            with _RCA_CACHE_LOCK:
                hit = _RCA_CACHE.get(cache_key)
                if hit is not None and (now_mono - hit[0]) < _RCA_CACHE_TTL_SEC:
                    return hit[1]
            return _analyze_root_causes_impl(
                db,
                site_id=site_id,
                allowed_site_ids=allowed_site_ids,
                hours=hours,
                include_stale=include_stale,
                emit_events=emit_events,
                now=now,
                use_cache=True,
                cache_key=cache_key,
            )
        finally:
            inflight_lock.release()
    return _analyze_root_causes_impl(
        db,
        site_id=site_id,
        allowed_site_ids=allowed_site_ids,
        hours=hours,
        include_stale=include_stale,
        emit_events=emit_events,
        now=now,
        use_cache=False,
        cache_key=cache_key,
    )


def _analyze_root_causes_impl(
    db: Session,
    *,
    site_id: int | None = None,
    allowed_site_ids: set[int] | None = None,
    hours: int = 24,
    include_stale: bool = False,
    emit_events: bool = False,
    now: datetime | None = None,
    use_cache: bool = False,
    cache_key: tuple[Any, ...] = (),
) -> dict[str, Any]:
    ref_now = now or datetime.now(timezone.utc)
    since = ref_now - timedelta(hours=max(1, min(hours, 168)))
    dev_clauses = _site_filter(Device.site_id, site_id, allowed_site_ids)

    dev_stmt = select(
        Device.id,
        Device.device_uid,
        Device.site_id,
        Device.ip_address,
        Device.hostname,
        Device.category,
        Device.status,
    )
    if dev_clauses:
        dev_stmt = dev_stmt.where(*dev_clauses)
    devices = [
        SimpleNamespace(
            id=r[0],
            device_uid=r[1],
            site_id=r[2],
            ip_address=r[3],
            hostname=r[4],
            category=r[5],
            status=r[6],
        )
        for r in db.execute(dev_stmt).all()
    ]
    dev_by_id: dict[int, Any] = {d.id: d for d in devices}
    dev_by_uid = {d.device_uid: d for d in devices if d.device_uid is not None}
    dev_by_site_ip: dict[tuple[int | None, str], Any] = {(d.site_id, d.ip_address): d for d in devices}

    if not dev_by_id:
        return {
            "generated_at": ref_now.isoformat(),
            "site_id": site_id,
            "window_hours": hours,
            "summary": {
                "total_open_incidents": 0,
                "rca_groups": 0,
                "confirmed_root_causes": 0,
                "unconfirmed_hypotheses": 0,
                "total_blast_radius_devices": 0,
            },
            "groups": [],
            "limitations": ["No devices found in selected scope."],
        }

    # Open device incidents (JOIN Device to avoid giant IN lists)
    inc_stmt = select(Incident).join(Device, Incident.device_id == Device.id).where(Incident.status == "open")
    if dev_clauses:
        inc_stmt = inc_stmt.where(*dev_clauses)
    open_incidents = list(db.scalars(inc_stmt))
    open_inc_by_dev: dict[int, Incident] = {}
    for inc in open_incidents:
        existing = open_inc_by_dev.get(inc.device_id)
        if existing is None or inc.started_at < existing.started_at:
            open_inc_by_dev[inc.device_id] = inc

    # Services & open service incidents
    svc_stmt = select(Service).join(Device, Service.device_id == Device.id)
    if dev_clauses:
        svc_stmt = svc_stmt.where(*dev_clauses)
    services = list(db.scalars(svc_stmt))
    services_by_dev: dict[int, list[Service]] = {}
    for svc in services:
        services_by_dev.setdefault(svc.device_id, []).append(svc)
    open_svc_incidents = list(
        db.scalars(select(ServiceIncident).where(ServiceIncident.status == "open"))
    )
    open_svc_by_svc_id = {si.service_id: si for si in open_svc_incidents}

    # Build directed upstream -> downstream dependency graph STRICTLY within same site_id
    iface_stmt = select(NetworkInterface.id, NetworkInterface.device_id, NetworkInterface.name).join(
        Device, NetworkInterface.device_id == Device.id
    )
    if dev_clauses:
        iface_stmt = iface_stmt.where(*dev_clauses)
    interfaces = {
        r[0]: SimpleNamespace(id=r[0], device_id=r[1], name=r[2])
        for r in db.execute(iface_stmt).all()
    }
    nb_stmt = (
        select(NeighborObservation)
        .join(NetworkInterface, NeighborObservation.local_interface_id == NetworkInterface.id)
        .join(Device, NetworkInterface.device_id == Device.id)
    )
    if dev_clauses:
        nb_stmt = nb_stmt.where(*dev_clauses)
    neighbors = list(db.scalars(nb_stmt)) if interfaces else []

    upstream_map: dict[int, set[int]] = {}
    downstream_map: dict[int, set[int]] = {}
    stale_links_skipped = 0
    incomplete_links_skipped = 0
    cross_site_links_blocked = 0

    for obs in neighbors:
        local_iface = interfaces.get(obs.local_interface_id)
        local_dev = dev_by_id.get(local_iface.device_id) if local_iface else None
        if local_dev is None:
            continue
        is_stale = obs.expires_at <= ref_now
        if is_stale and not include_stale:
            stale_links_skipped += 1
            continue
        if obs.remote_device_id is None:
            incomplete_links_skipped += 1
            continue
        remote_dev = dev_by_id.get(obs.remote_device_id)
        if remote_dev is None:
            cross_site_links_blocked += 1
            continue
        if remote_dev.site_id != local_dev.site_id:
            cross_site_links_blocked += 1
            continue
        if remote_dev.id == local_dev.id:
            continue
        downstream_map.setdefault(local_dev.id, set()).add(remote_dev.id)
        upstream_map.setdefault(remote_dev.id, set()).add(local_dev.id)

    # Include HotelRoomAssignment dependencies strictly within the same site_id
    assign_stmt = (
        select(HotelRoomAssignment)
        .join(Device, HotelRoomAssignment.device_id == Device.id)
        .where(HotelRoomAssignment.switch_ip.is_not(None))
    )
    if dev_clauses:
        assign_stmt = assign_stmt.where(*dev_clauses)
    assignments = list(db.scalars(assign_stmt))
    for assign in assignments:
        ep = dev_by_id.get(assign.device_id)
        if ep is None or not assign.switch_ip:
            continue
        sw = dev_by_site_ip.get((ep.site_id, assign.switch_ip))
        if sw is None or sw.id == ep.id:
            continue
        downstream_map.setdefault(sw.id, set()).add(ep.id)
        upstream_map.setdefault(ep.id, set()).add(sw.id)

    # Recent changes & port incidents for cross-signal correlation
    ch_stmt = select(InfrastructureChange).where(InfrastructureChange.created_at >= since)
    if site_id is not None:
        ch_stmt = ch_stmt.where(InfrastructureChange.site_id == site_id)
    elif allowed_site_ids is not None:
        ch_stmt = ch_stmt.where(InfrastructureChange.site_id.in_(allowed_site_ids))
    changes = list(db.scalars(ch_stmt.order_by(InfrastructureChange.created_at.desc()).limit(500)))
    changes_by_dev: dict[int, list[InfrastructureChange]] = {}
    for ch in changes:
        if ch.device_id is not None:
            changes_by_dev.setdefault(ch.device_id, []).append(ch)

    dev_uids = [d.device_uid for d in devices if d.device_uid is not None]
    port_rules = (
        list(db.scalars(select(PortAlertRuleRecord).where(PortAlertRuleRecord.device_uid.in_(dev_uids))))
        if dev_uids
        else []
    )
    rule_by_id = {r.id: r for r in port_rules}
    open_port_incidents = (
        list(
            db.scalars(
                select(PortIncident).where(
                    PortIncident.status == "open",
                    PortIncident.rule_id.in_(list(rule_by_id.keys())),
                )
            )
        )
        if rule_by_id
        else []
    )
    port_inc_by_dev: dict[int, list[tuple[PortIncident, PortAlertRuleRecord]]] = {}
    for pi in open_port_incidents:
        rule = rule_by_id.get(pi.rule_id)
        if rule and rule.device_uid in dev_by_uid:
            port_inc_by_dev.setdefault(dev_by_uid[rule.device_uid].id, []).append((pi, rule))

    def _is_impacted(did: int) -> bool:
        d = dev_by_id.get(did)
        return d is not None and (did in open_inc_by_dev or d.status == "offline")

    # Multi-hop upstream traversal with cycle guard & redundant-path awareness
    def _find_root_ancestor(start_id: int) -> tuple[int, list[int], bool, bool]:
        """Return (root_id, hop_path, cycle_detected, redundant_online_upstream)."""
        visited: set[int] = {start_id}
        path: list[int] = [start_id]
        curr = start_id
        cycle_detected = False
        redundant_online = False

        for _ in range(10):
            ups = sorted(upstream_map.get(curr, set()))
            if not ups:
                break
            offline_ups = [u for u in ups if _is_impacted(u)]
            online_ups = [u for u in ups if u not in offline_ups and dev_by_id.get(u) and dev_by_id[u].status == "online"]
            if online_ups and offline_ups:
                redundant_online = True
            if not offline_ups:
                break
            if online_ups:
                # Redundant active path remains online; do not blindly blame the offline peer as sole root
                break
            # Prefer an upstream not yet visited; if all visited, we hit a cycle
            next_up = next((u for u in offline_ups if u not in visited), None)
            if next_up is None:
                cycle_detected = True
                break
            visited.add(next_up)
            path.append(next_up)
            curr = next_up

        return curr, list(reversed(path)), cycle_detected, redundant_online

    # Group open incidents by resolved root_id (independent incidents stay in separate groups!)
    grouped_incidents: dict[int, list[Incident]] = {}
    group_meta: dict[int, dict[str, Any]] = {}
    for inc in sorted(open_incidents, key=lambda x: x.id):
        root_id, path, cycle_det, redundant_on = _find_root_ancestor(inc.device_id)
        grouped_incidents.setdefault(root_id, []).append(inc)
        meta = group_meta.setdefault(
            root_id,
            {"paths": [], "cycle_detected": False, "redundant_online": False},
        )
        meta["paths"].append(path)
        meta["cycle_detected"] = meta["cycle_detected"] or cycle_det
        meta["redundant_online"] = meta["redundant_online"] or redundant_on

    def _compute_blast_radius(root_id: int) -> dict[str, Any]:
        visited: set[int] = {root_id}
        queue: deque[int] = deque([root_id])
        while queue:
            cur = queue.popleft()
            for child in sorted(downstream_map.get(cur, set())):
                if child not in visited:
                    visited.add(child)
                    queue.append(child)

        # Include all devices in the group's open incidents as well
        for inc in grouped_incidents.get(root_id, []):
            visited.add(inc.device_id)

        buckets = {"switches": 0, "access_points": 0, "ip_phones": 0, "other": 0}
        subnets: set[str] = set()
        affected_devices: list[dict[str, Any]] = []
        affected_services: list[dict[str, Any]] = []

        for did in sorted(visited):
            d = dev_by_id.get(did)
            if d is None:
                continue
            buckets[_classify_bucket(d)] += 1
            sub = _subnet_of(d.ip_address)
            if sub:
                subnets.add(sub)
            affected_devices.append(
                {
                    "device_id": d.id,
                    "hostname": d.hostname,
                    "ip_address": d.ip_address,
                    "category": d.category,
                    "status": d.status,
                    "is_root": d.id == root_id,
                }
            )
            for svc in services_by_dev.get(d.id, []):
                si = open_svc_by_svc_id.get(svc.id)
                affected_services.append(
                    {
                        "service_id": svc.id,
                        "name": svc.name,
                        "protocol": svc.protocol,
                        "device_id": d.id,
                        "incident_open": si is not None,
                    }
                )

        return {
            "total_devices": len(affected_devices),
            "switches": buckets["switches"],
            "access_points": buckets["access_points"],
            "ip_phones": buckets["ip_phones"],
            "other_devices": buckets["other"],
            "services_count": len(affected_services),
            "subnets": sorted(subnets),
            "affected_devices": affected_devices[:100],
            "affected_services": affected_services[:50],
        }

    groups: list[dict[str, Any]] = []
    for root_id, incs in grouped_incidents.items():
        root_dev = dev_by_id.get(root_id)
        if root_dev is None:
            continue
        meta = group_meta[root_id]
        blast = _compute_blast_radius(root_id)
        has_topology_children = len(downstream_map.get(root_id, set())) > 0
        has_upstream = len(upstream_map.get(root_id, set())) > 0

        evidence: list[str] = []
        limitations: list[str] = []

        for inc in incs[:10]:
            d = dev_by_id.get(inc.device_id)
            label = _dev_label(d) if d else f"device#{inc.device_id}"
            evidence.append(f"Open {inc.severity} incident #{inc.id} on {label}: {inc.reason}")

        # Correlate change stream & port incidents across root + impacted devices
        correlated_changes: list[dict[str, Any]] = []
        seen_change_ids: set[int] = set()
        check_dev_ids = {root_id} | {inc.device_id for inc in incs}
        for did in sorted(check_dev_ids):
            for ch in changes_by_dev.get(did, []):
                if ch.id in seen_change_ids:
                    continue
                if ch.category in {"config_change", "topology_link", "flapping", "incident", "device_lifecycle"}:
                    seen_change_ids.add(ch.id)
                    correlated_changes.append(
                        {
                            "id": ch.id,
                            "device_id": ch.device_id,
                            "category": ch.category,
                            "event_type": ch.event_type,
                            "severity": ch.severity,
                            "summary": ch.summary,
                            "created_at": ch.created_at.isoformat() if ch.created_at else None,
                        }
                    )
            for pi, rule in port_inc_by_dev.get(did, []):
                evidence.append(f"Open port incident #{pi.id} ({rule.kind}) on interface {rule.expected_name or rule.interface_key}")

        correlated_changes.sort(key=lambda c: c["created_at"] or "", reverse=True)
        if correlated_changes:
            evidence.append(
                f"Correlated {len(correlated_changes)} recent change-stream event(s) (latest: {correlated_changes[0]['event_type']})"
            )

        if stale_links_skipped > 0:
            limitations.append(f"{stale_links_skipped} stale neighbor observation(s) excluded from root-cause proof")
        if incomplete_links_skipped > 0:
            limitations.append(f"{incomplete_links_skipped} unresolved neighbor observation(s) lack remote device identity")
        if meta["cycle_detected"]:
            limitations.append("Cyclic dependency detected in topology graph; traversal halted safely")
        if meta["redundant_online"]:
            limitations.append("Redundant/backup upstream path remains online; single-link outage not solely causal")

        # Strict epistemic confidence & confirmation rules
        root_cause_confirmed = False
        if len(incs) > 1 and has_topology_children and not meta["redundant_online"] and not meta["cycle_detected"]:
            confidence = "high"
            confidence_score = 88 if correlated_changes else 80
            root_cause_confirmed = True
            hypothesis = (
                f"Probable upstream outage at {_dev_label(root_dev)} impacting {len(incs)} open incident(s) "
                f"across {blast['total_devices']} reachable device(s)"
            )
            evidence.append(f"Multi-hop topology confirms {blast['total_devices']} downstream device(s) depend on {_dev_label(root_dev)}")
        elif has_topology_children and _is_impacted(root_id) and not meta["redundant_online"]:
            confidence = "medium"
            confidence_score = 65
            hypothesis = f"Candidate upstream issue at {_dev_label(root_dev)} with {blast['total_devices']} downstream device(s) in dependency scope"
            limitations.append("Single open incident in group; full multi-device impact not corroborated by multiple incidents")
        elif has_upstream and not meta["redundant_online"]:
            confidence = "medium"
            confidence_score = 60
            hypothesis = f"Likely isolated device or access-link issue at {_dev_label(root_dev)}; upstream dependencies remain online"
            evidence.append("Recorded upstream neighbors are online")
        else:
            confidence = "low"
            confidence_score = 35
            hypothesis = f"Unconfirmed outage hypothesis for {_dev_label(root_dev)} (insufficient topology corroboration)"
            if not has_topology_children and not has_upstream:
                limitations.append("No fresh LLDP/FDB/assignment links connect this device to a verified topology tree")

        group_obj = {
            "group_id": f"rca-site{root_dev.site_id or 0}-dev{root_dev.id}",
            "site_id": root_dev.site_id,
            "root_device": {
                "device_id": root_dev.id,
                "hostname": root_dev.hostname,
                "ip_address": root_dev.ip_address,
                "category": root_dev.category,
                "status": root_dev.status,
            },
            "hypothesis": hypothesis,
            "root_cause_confirmed": root_cause_confirmed,
            "confidence": confidence,
            "confidence_score": confidence_score,
            "incident_count": len(incs),
            "incident_ids": [i.id for i in incs],
            "blast_radius": blast,
            "correlated_changes": correlated_changes[:20],
            "evidence": evidence,
            "limitations": limitations,
        }
        groups.append(group_obj)

        if emit_events:
            from app.services.change_stream import record_infrastructure_change

            record_infrastructure_change(
                db,
                device_id=root_dev.id,
                site_id=root_dev.site_id,
                category="incident",
                event_type="RCA_ROOT_CAUSE_DETECTED",
                severity="critical" if root_cause_confirmed else "warning",
                source="rca_engine",
                summary=hypothesis[:255],
                details={
                    "group_id": group_obj["group_id"],
                    "confidence": confidence,
                    "confidence_score": confidence_score,
                    "root_cause_confirmed": root_cause_confirmed,
                    "incident_ids": group_obj["incident_ids"],
                    "blast_radius_total": blast["total_devices"],
                },
            )

    if emit_events and groups:
        db.commit()

    groups.sort(key=lambda g: (g["confidence_score"], g["blast_radius"]["total_devices"]), reverse=True)

    global_limitations: list[str] = []
    if stale_links_skipped:
        global_limitations.append(f"Excluded {stale_links_skipped} stale neighbor observation(s) (expired TTL).")
    if incomplete_links_skipped:
        global_limitations.append(f"Skipped {incomplete_links_skipped} incomplete neighbor observation(s) without resolved remote device.")
    if cross_site_links_blocked:
        global_limitations.append(f"Blocked {cross_site_links_blocked} cross-site neighbor reference(s) to preserve site isolation.")

    result = {
        "generated_at": ref_now.isoformat(),
        "site_id": site_id,
        "window_hours": hours,
        "summary": {
            "total_open_incidents": len(open_incidents),
            "rca_groups": len(groups),
            "confirmed_root_causes": sum(1 for g in groups if g["root_cause_confirmed"]),
            "unconfirmed_hypotheses": sum(1 for g in groups if not g["root_cause_confirmed"]),
            "total_blast_radius_devices": sum(g["blast_radius"]["total_devices"] for g in groups),
        },
        "groups": groups,
        "limitations": global_limitations,
    }
    if use_cache:
        with _RCA_CACHE_LOCK:
            if len(_RCA_CACHE) >= 128:
                oldest_key = min(_RCA_CACHE, key=lambda k: _RCA_CACHE[k][0])
                _RCA_CACHE.pop(oldest_key, None)
            _RCA_CACHE[cache_key] = (time.monotonic(), result)
    return result
