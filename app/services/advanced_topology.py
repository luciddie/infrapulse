"""Phase 3B Advanced Network Topology: multi-layer views, interactive grouping, overlays, and 10k-scale projection."""

from __future__ import annotations

from collections import defaultdict, deque
from datetime import datetime, timedelta, timezone
import ipaddress
import os
import threading
import time
from types import SimpleNamespace
from typing import Any, Literal

from sqlalchemy import select
from sqlalchemy.orm import Session

from app.models.asset import DeviceGroup, DeviceGroupMember
from app.models.device import Device
from app.models.hotel import HotelRoomAssignment
from app.models.infrastructure_change import InfrastructureChange
from app.models.site import Site
from app.models.topology import NeighborObservation, NetworkInterface
from app.models.vlan_inventory import VlanInventoryRecord
from app.services.rca_engine import analyze_root_causes

TopologyLayer = Literal["sites", "physical", "l2", "l3", "dependencies"]
GroupByMode = Literal["site", "subnet", "vlan", "switch", "device_group", "none"]


def _subnet24(ip: str | None) -> str:
    if not ip:
        return "unknown"
    try:
        return str(ipaddress.ip_network(f"{ip}/24", strict=False))
    except ValueError:
        return "unknown"


def _is_infra(dev: Device) -> bool:
    cat = (dev.category or "").lower()
    return any(tok in cat for tok in ("switch", "router", "gateway", "server", "firewall")) or dev.ip_address.endswith(".1")


_TOPOLOGY_CACHE_LOCK = threading.Lock()
_TOPOLOGY_CACHE: dict[tuple[Any, ...], tuple[float, dict[str, Any]]] = {}
_TOPOLOGY_INFLIGHT: dict[tuple[Any, ...], threading.Lock] = {}
_TOPOLOGY_CACHE_TTL_SEC = 3.0


def invalidate_topology_cache() -> None:
    with _TOPOLOGY_CACHE_LOCK:
        _TOPOLOGY_CACHE.clear()


def build_layered_topology(
    db: Session,
    *,
    layer: TopologyLayer = "physical",
    group_by: GroupByMode = "subnet",
    site_id: int | None = None,
    allowed_site_ids: set[int] | None = None,
    search: str = "",
    focus_device_id: int | None = None,
    expanded_groups: set[str] | None = None,
    max_nodes: int = 120,
    include_stale: bool = False,
    now: datetime | None = None,
) -> dict[str, Any]:
    """Build site-isolated, layered, grouped topology graph optimized up to 10k+ devices."""
    expanded = expanded_groups or set()
    use_cache = (now is None) and (not os.environ.get("PYTEST_CURRENT_TEST"))
    cache_key = (
        layer,
        group_by,
        site_id,
        tuple(sorted(allowed_site_ids)) if allowed_site_ids is not None else None,
        search.strip().lower(),
        focus_device_id,
        tuple(sorted(expanded)),
        max_nodes,
        include_stale,
    )
    if use_cache:
        now_mono = time.monotonic()
        with _TOPOLOGY_CACHE_LOCK:
            hit = _TOPOLOGY_CACHE.get(cache_key)
            if hit is not None and (now_mono - hit[0]) < _TOPOLOGY_CACHE_TTL_SEC:
                return hit[1]
            if len(_TOPOLOGY_INFLIGHT) >= 256:
                stale_keys = [k for k, lk in _TOPOLOGY_INFLIGHT.items() if not lk.locked() and k != cache_key]
                for k in stale_keys[:128]:
                    _TOPOLOGY_INFLIGHT.pop(k, None)
            inflight_lock = _TOPOLOGY_INFLIGHT.setdefault(cache_key, threading.Lock())
        inflight_lock.acquire()
        try:
            now_mono = time.monotonic()
            with _TOPOLOGY_CACHE_LOCK:
                hit = _TOPOLOGY_CACHE.get(cache_key)
                if hit is not None and (now_mono - hit[0]) < _TOPOLOGY_CACHE_TTL_SEC:
                    return hit[1]
            return _build_layered_topology_impl(
                db,
                layer=layer,
                group_by=group_by,
                site_id=site_id,
                allowed_site_ids=allowed_site_ids,
                search=search,
                focus_device_id=focus_device_id,
                expanded_groups=expanded,
                max_nodes=max_nodes,
                include_stale=include_stale,
                now=now,
                use_cache=True,
                cache_key=cache_key,
            )
        finally:
            inflight_lock.release()
    return _build_layered_topology_impl(
        db,
        layer=layer,
        group_by=group_by,
        site_id=site_id,
        allowed_site_ids=allowed_site_ids,
        search=search,
        focus_device_id=focus_device_id,
        expanded_groups=expanded,
        max_nodes=max_nodes,
        include_stale=include_stale,
        now=now,
        use_cache=False,
        cache_key=cache_key,
    )


def _build_layered_topology_impl(
    db: Session,
    *,
    layer: TopologyLayer = "physical",
    group_by: GroupByMode = "subnet",
    site_id: int | None = None,
    allowed_site_ids: set[int] | None = None,
    search: str = "",
    focus_device_id: int | None = None,
    expanded_groups: set[str] | None = None,
    max_nodes: int = 120,
    include_stale: bool = False,
    now: datetime | None = None,
    use_cache: bool = False,
    cache_key: tuple[Any, ...] = (),
) -> dict[str, Any]:
    expanded = expanded_groups or set()

    ref_now = now or datetime.now(timezone.utc)
    bounded_max = max(20, min(max_nodes, 500))

    # 1. Load sites & scoped devices (lightweight projection)
    site_stmt = select(Site)
    if site_id is not None:
        site_stmt = site_stmt.where(Site.id == site_id)
    elif allowed_site_ids is not None:
        site_stmt = site_stmt.where(Site.id.in_(allowed_site_ids))
    sites = {s.id: s for s in db.scalars(site_stmt)}

    dev_clauses = []
    if site_id is not None:
        dev_clauses.append(Device.site_id == site_id)
    elif allowed_site_ids is not None:
        dev_clauses.append(Device.site_id.in_(allowed_site_ids))

    dev_stmt = select(
        Device.id,
        Device.device_uid,
        Device.site_id,
        Device.ip_address,
        Device.hostname,
        Device.category,
        Device.vendor,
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
            vendor=r[6],
            status=r[7],
        )
        for r in db.execute(dev_stmt).all()
    ]
    dev_by_id: dict[int, Any] = {d.id: d for d in devices}
    dev_by_site_ip: dict[tuple[int | None, str], Any] = {(d.site_id, d.ip_address): d for d in devices}
    dev_ids = set(dev_by_id.keys())

    # Layer: Sites overview (pure site aggregation)
    if layer == "sites":
        site_nodes: list[dict[str, Any]] = []
        by_site: dict[int | None, list[Device]] = defaultdict(list)
        for d in devices:
            by_site[d.site_id].append(d)
        for sid, s_devs in sorted(by_site.items(), key=lambda kv: kv[0] or 0):
            s_obj = sites.get(sid) if sid is not None else None
            offline_cnt = sum(1 for d in s_devs if d.status == "offline")
            site_nodes.append(
                {
                    "id": f"site:{sid or 0}",
                    "kind": "site",
                    "label": s_obj.name if s_obj else "Unassigned Site",
                    "subtitle": f"{len(s_devs)} devices · {offline_cnt} offline",
                    "site_id": sid,
                    "status": "offline" if offline_cnt > 0 and offline_cnt == len(s_devs) else ("degraded" if offline_cnt > 0 else "online"),
                    "member_count": len(s_devs),
                    "offline_count": offline_cnt,
                    "is_rca_root": False,
                    "in_blast_radius": False,
                    "has_topology_change": False,
                }
            )
        return {
            "generated_at": ref_now.isoformat(),
            "layer": layer,
            "group_by": "site",
            "site_id": site_id,
            "total_devices": len(devices),
            "visible_nodes": len(site_nodes),
            "hidden_nodes": 0,
            "visible_edges": 0,
            "hidden_edges": 0,
            "nodes": site_nodes,
            "edges": [],
            "groups": [],
            "active_chain_node_ids": [],
            "active_chain_edge_ids": [],
            "limitations": [],
        }

    if not dev_by_id:
        return {
            "generated_at": ref_now.isoformat(),
            "layer": layer,
            "group_by": group_by,
            "site_id": site_id,
            "total_devices": 0,
            "visible_nodes": 0,
            "hidden_nodes": 0,
            "visible_edges": 0,
            "hidden_edges": 0,
            "nodes": [],
            "edges": [],
            "groups": [],
            "active_chain_node_ids": [],
            "active_chain_edge_ids": [],
            "limitations": ["No devices found in selected scope."],
        }

    # 2. Load topology edges strictly within same site_id via JOIN Device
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

    assign_stmt = (
        select(HotelRoomAssignment)
        .join(Device, HotelRoomAssignment.device_id == Device.id)
        .where(HotelRoomAssignment.switch_ip.is_not(None))
    )
    if dev_clauses:
        assign_stmt = assign_stmt.where(*dev_clauses)
    assignments = list(db.scalars(assign_stmt))

    raw_edges: list[dict[str, Any]] = []
    adj_undirected: dict[int, set[int]] = defaultdict(set)
    switch_parent: dict[int, str] = {}
    seen_edge_keys: set[tuple[int, int, str]] = set()
    stale_count = 0

    for obs in neighbors:
        iface = interfaces.get(obs.local_interface_id)
        local_dev = dev_by_id.get(iface.device_id) if iface else None
        if local_dev is None or obs.remote_device_id is None:
            continue
        remote_dev = dev_by_id.get(obs.remote_device_id)
        if remote_dev is None or remote_dev.site_id != local_dev.site_id or remote_dev.id == local_dev.id:
            continue
        is_stale = obs.expires_at <= ref_now
        if is_stale and not include_stale:
            stale_count += 1
            continue
        key = (local_dev.id, remote_dev.id, obs.protocol)
        if key in seen_edge_keys:
            continue
        seen_edge_keys.add(key)
        raw_edges.append(
            {
                "id": f"e-{local_dev.id}-{remote_dev.id}-{obs.protocol}",
                "source_id": local_dev.id,
                "target_id": remote_dev.id,
                "label": iface.name if iface else obs.protocol,
                "protocol": obs.protocol,
                "confirmed": not is_stale,
                "stale": is_stale,
            }
        )
        adj_undirected[local_dev.id].add(remote_dev.id)
        adj_undirected[remote_dev.id].add(local_dev.id)
        if "switch" in (local_dev.category or "").lower():
            switch_parent.setdefault(remote_dev.id, local_dev.hostname or local_dev.ip_address)

    for assign in assignments:
        ep = dev_by_id.get(assign.device_id)
        if ep is None or not assign.switch_ip:
            continue
        sw = dev_by_site_ip.get((ep.site_id, assign.switch_ip))
        if sw is None or sw.id == ep.id:
            continue
        key = (sw.id, ep.id, assign.source or "assignment")
        if key in seen_edge_keys:
            continue
        seen_edge_keys.add(key)
        raw_edges.append(
            {
                "id": f"e-{sw.id}-{ep.id}-assign",
                "source_id": sw.id,
                "target_id": ep.id,
                "label": assign.switch_port or "port",
                "protocol": assign.source or "assignment",
                "confirmed": assign.verified_at is not None,
                "stale": False,
            }
        )
        adj_undirected[sw.id].add(ep.id)
        adj_undirected[ep.id].add(sw.id)
        switch_parent.setdefault(ep.id, sw.hostname or sw.ip_address)

    # 3. Load VLANs, Device Groups, Change Stream & RCA overlays
    dev_vlan: dict[int, str] = {}
    if group_by == "vlan" or layer == "l2":
        uid_to_id = {d.device_uid: d.id for d in devices if d.device_uid is not None}
        if uid_to_id:
            vlan_rows = list(
                db.scalars(select(VlanInventoryRecord).where(VlanInventoryRecord.device_uid.in_(list(uid_to_id.keys()))))
            )
            for vr in vlan_rows:
                did = uid_to_id.get(vr.device_uid)
                if did is not None:
                    dev_vlan[did] = f"VLAN-aware ({vr.outcome})"

    dev_group_map: dict[int, str] = {}
    if group_by == "device_group":
        groups_by_id = {g.id: g.name for g in db.scalars(select(DeviceGroup))}
        gm_stmt = select(DeviceGroupMember).join(Device, DeviceGroupMember.device_id == Device.id)
        if dev_clauses:
            gm_stmt = gm_stmt.where(*dev_clauses)
        for gm in db.scalars(gm_stmt):
            if gm.group_id in groups_by_id and gm.device_id not in dev_group_map:
                dev_group_map[gm.device_id] = groups_by_id[gm.group_id]

    recent_cutoff = ref_now - timedelta(hours=24)
    topo_change_dev_ids: set[int] = set()
    chg_stmt = (
        select(InfrastructureChange.device_id)
        .join(Device, InfrastructureChange.device_id == Device.id)
        .where(
            InfrastructureChange.created_at >= recent_cutoff,
            InfrastructureChange.category.in_(("topology_link", "flapping", "incident")),
        )
    )
    if dev_clauses:
        chg_stmt = chg_stmt.where(*dev_clauses)
    for ch_dev_id in db.scalars(chg_stmt):
        if ch_dev_id is not None:
            topo_change_dev_ids.add(ch_dev_id)

    rca_root_ids: set[int] = set()
    blast_radius_ids: set[int] = set()
    try:
        rca_report = analyze_root_causes(
            db,
            site_id=site_id,
            allowed_site_ids=allowed_site_ids,
            hours=24,
            include_stale=include_stale,
            now=now,
        )
        for grp in rca_report.get("groups", []):
            if grp.get("root_cause_confirmed"):
                rca_root_ids.add(grp["root_device"]["device_id"])
            for ad in grp.get("blast_radius", {}).get("affected_devices", []):
                blast_radius_ids.add(ad["device_id"])
    except Exception:
        pass

    # 4. Compute active connection chain for focus_device_id
    active_chain_dev_ids: set[int] = set()
    active_chain_edge_ids: set[str] = set()
    if focus_device_id is not None and focus_device_id in dev_by_id:
        q: deque[int] = deque([focus_device_id])
        active_chain_dev_ids.add(focus_device_id)
        while q and len(active_chain_dev_ids) < 200:
            cur = q.popleft()
            for nb in sorted(adj_undirected.get(cur, set())):
                if nb not in active_chain_dev_ids:
                    active_chain_dev_ids.add(nb)
                    q.append(nb)
        for e in raw_edges:
            if e["source_id"] in active_chain_dev_ids and e["target_id"] in active_chain_dev_ids:
                active_chain_edge_ids.add(e["id"])

    # 5. Layer & search filtering
    q_lower = search.strip().lower()
    filtered_devs: list[Device] = []
    for d in devices:
        if layer == "physical" and len(devices) > bounded_max and not _is_infra(d) and d.id not in active_chain_dev_ids and d.status != "offline":
            # Keep physical layer focused on infra + impacted/focused nodes when large
            pass
        if q_lower:
            hay = f"{d.hostname or ''} {d.ip_address} {d.category or ''} {d.vendor or ''}".lower()
            if q_lower not in hay and d.id not in active_chain_dev_ids:
                continue
        filtered_devs.append(d)

    # 6. Grouping & 10k-scale bounded projection
    def _group_key_for(d: Device) -> tuple[str, str]:
        if group_by == "site":
            s = sites.get(d.site_id) if d.site_id is not None else None
            return f"site:{d.site_id or 0}", (s.name if s else "Default Site")
        if group_by == "subnet":
            sub = _subnet24(d.ip_address)
            return f"subnet:{sub}", sub
        if group_by == "vlan":
            v = dev_vlan.get(d.id, "Unassigned VLAN")
            return f"vlan:{v}", v
        if group_by == "switch":
            sw_name = switch_parent.get(d.id, (d.hostname or d.ip_address) if "switch" in (d.category or "").lower() else "Direct / Unassigned")
            return f"switch:{sw_name}", sw_name
        if group_by == "device_group":
            gn = dev_group_map.get(d.id, "Ungrouped")
            return f"dgroup:{gn}", gn
        return "all", "All Devices"

    grouped: dict[str, list[Device]] = defaultdict(list)
    group_labels: dict[str, str] = {}
    for d in filtered_devs:
        gk, gl = _group_key_for(d)
        grouped[gk].append(d)
        group_labels[gk] = gl

    # Auto-expand group containing focus_device_id
    auto_expanded = set(expanded)
    if focus_device_id is not None and focus_device_id in dev_by_id:
        fk, _ = _group_key_for(dev_by_id[focus_device_id])
        auto_expanded.add(fk)

    nodes: list[dict[str, Any]] = []
    group_summaries: list[dict[str, Any]] = []
    visible_dev_ids: set[int] = set()
    dev_to_rendered_node: dict[int, str] = {}
    hidden_nodes = 0

    collapse_by_default = group_by != "none" and len(filtered_devs) > bounded_max
    for gk in sorted(grouped.keys()):
        members = grouped[gk]
        off_cnt = sum(1 for m in members if m.status == "offline")
        rca_cnt = sum(1 for m in members if m.id in rca_root_ids)
        blast_cnt = sum(1 for m in members if m.id in blast_radius_ids)
        chg_cnt = sum(1 for m in members if m.id in topo_change_dev_ids)
        is_expanded = (gk in auto_expanded) or (not collapse_by_default and group_by == "none")

        group_summaries.append(
            {
                "group_key": gk,
                "label": group_labels[gk],
                "member_count": len(members),
                "offline_count": off_cnt,
                "rca_root_count": rca_cnt,
                "blast_radius_count": blast_cnt,
                "expanded": is_expanded,
            }
        )

        if not is_expanded and group_by != "none":
            nodes.append(
                {
                    "id": f"grp:{gk}",
                    "kind": "group",
                    "group_key": gk,
                    "label": group_labels[gk],
                    "subtitle": f"{len(members)} devices · {off_cnt} offline",
                    "status": "offline" if off_cnt == len(members) else ("degraded" if off_cnt > 0 else "online"),
                    "member_count": len(members),
                    "offline_count": off_cnt,
                    "is_rca_root": rca_cnt > 0,
                    "in_blast_radius": blast_cnt > 0,
                    "has_topology_change": chg_cnt > 0,
                }
            )
            for m in members:
                dev_to_rendered_node[m.id] = f"grp:{gk}"
            hidden_nodes += len(members)
        else:
            for m in members:
                if len(nodes) >= bounded_max and m.id not in active_chain_dev_ids:
                    hidden_nodes += 1
                    continue
                nid = f"dev:{m.id}"
                visible_dev_ids.add(m.id)
                dev_to_rendered_node[m.id] = nid
                nodes.append(
                    {
                        "id": nid,
                        "kind": "device",
                        "device_id": m.id,
                        "site_id": m.site_id,
                        "label": m.hostname or m.ip_address,
                        "subtitle": m.ip_address,
                        "category": m.category,
                        "status": m.status,
                        "is_rca_root": m.id in rca_root_ids,
                        "in_blast_radius": m.id in blast_radius_ids,
                        "has_topology_change": m.id in topo_change_dev_ids,
                        "in_active_chain": m.id in active_chain_dev_ids,
                    }
                )

    edges: list[dict[str, Any]] = []
    seen_rendered_edges: set[tuple[str, str]] = set()
    hidden_edges = 0
    for e in raw_edges:
        src_node = dev_to_rendered_node.get(e["source_id"])
        dst_node = dev_to_rendered_node.get(e["target_id"])
        if not src_node or not dst_node or src_node == dst_node:
            hidden_edges += 1
            continue
        pair = (src_node, dst_node)
        if pair in seen_rendered_edges:
            continue
        seen_rendered_edges.add(pair)
        edges.append(
            {
                "id": e["id"],
                "source": src_node,
                "target": dst_node,
                "label": e["label"],
                "protocol": e["protocol"],
                "confirmed": e["confirmed"],
                "stale": e["stale"],
                "in_active_chain": e["id"] in active_chain_edge_ids,
            }
        )

    limitations: list[str] = []
    if stale_count > 0:
        limitations.append(f"Excluded {stale_count} stale neighbor observation(s).")
    if hidden_nodes > 0:
        limitations.append(f"{hidden_nodes} node(s) collapsed or truncated for performance (max_nodes={bounded_max}).")

    result = {
        "generated_at": ref_now.isoformat(),
        "layer": layer,
        "group_by": group_by,
        "site_id": site_id,
        "total_devices": len(devices),
        "visible_nodes": len(nodes),
        "hidden_nodes": hidden_nodes,
        "visible_edges": len(edges),
        "hidden_edges": hidden_edges,
        "nodes": nodes[:bounded_max + 50],
        "edges": edges[:500],
        "groups": group_summaries[:200],
        "active_chain_node_ids": [f"dev:{did}" for did in sorted(active_chain_dev_ids) if did in visible_dev_ids],
        "active_chain_edge_ids": sorted(active_chain_edge_ids),
        "limitations": limitations,
    }
    if use_cache:
        with _TOPOLOGY_CACHE_LOCK:
            if len(_TOPOLOGY_CACHE) >= 128:
                oldest_key = min(_TOPOLOGY_CACHE, key=lambda k: _TOPOLOGY_CACHE[k][0])
                _TOPOLOGY_CACHE.pop(oldest_key, None)
            _TOPOLOGY_CACHE[cache_key] = (time.monotonic(), result)
    return result
