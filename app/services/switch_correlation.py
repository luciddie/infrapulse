"""Unified Layer-2 switch correlation for ORIGO, SNMP, LLDP, and FDB observations."""
from datetime import datetime, timezone
from typing import Any

from sqlalchemy import select
from sqlalchemy.orm import Session

from app.models.device import Device
from app.models.network_agent import IntegrationSnapshot
from app.services.mikrotik_correlation import normalize_mac


def correlate_switch_observations(
    db: Session,
    observations: list[dict[str, Any]],
    *,
    source_vendor: str,
    source_host: str,
) -> dict[str, Any]:
    now = datetime.now(timezone.utc)
    by_kind: dict[str, list[dict[str, Any]]] = {}
    for obs in observations:
        kind = str(obs.get("kind") or "")
        data = obs.get("data")
        if kind and isinstance(data, dict):
            by_kind.setdefault(kind, []).append(data)

    fdb_entries = by_kind.get("fdb_entry", [])
    lldp_neighbors = by_kind.get("lldp_neighbor", [])
    vlans = by_kind.get("vlan", [])
    poe_ports = by_kind.get("poe_port", [])

    # Group observed MACs per switch port to distinguish access ports vs trunk/uplink ports
    port_macs: dict[str, set[str]] = {}
    mac_records: list[dict[str, Any]] = []
    for entry in fdb_entries:
        mac = normalize_mac(entry.get("mac") or entry.get("mac_address"))
        if not mac:
            continue
        port_label = str(entry.get("port") or entry.get("if_index") or entry.get("bridge_port") or "unknown")
        port_macs.setdefault(port_label, set()).add(mac)
        mac_records.append({
            "mac": mac,
            "port": port_label,
            "vlan_id": entry.get("vlan_id"),
            "if_index": entry.get("if_index"),
        })

    uplink_ports = sorted(p for p, macs in port_macs.items() if len(macs) > 1 and p != "unknown")
    matched_devices = 0
    access_port_bindings: list[dict[str, Any]] = []
    seen_macs: set[str] = set()

    for rec in mac_records:
        mac = rec["mac"]
        if mac in seen_macs:
            continue
        seen_macs.add(mac)
        dev = db.scalar(select(Device).where(Device.mac_address == mac))
        if dev is not None:
            matched_devices += 1
            dev.last_seen = now
        is_uplink = rec["port"] in uplink_ports
        if not is_uplink and rec["port"] != "unknown":
            access_port_bindings.append({
                "switch_host": source_host,
                "port": rec["port"],
                "mac": mac,
                "vlan_id": rec["vlan_id"],
                "device_id": dev.id if dev is not None else None,
                "ip_address": dev.ip_address if dev is not None else None,
                "confidence": "observed_single_mac",
            })

    findings: list[dict[str, Any]] = []
    if not fdb_entries and not lldp_neighbors:
        findings.append({
            "kind": "missing_observations",
            "severity": "info",
            "confidence": "insufficient_evidence",
            "source": f"{source_vendor}:{source_host}",
            "observed_at": now.isoformat(),
            "message": "No FDB or LLDP observations returned; switch port correlation skipped",
        })
    if uplink_ports:
        findings.append({
            "kind": "multi_mac_uplink_ports",
            "severity": "info",
            "confidence": "observed",
            "source": f"{source_vendor}:{source_host}",
            "observed_at": now.isoformat(),
            "evidence": {"uplink_ports": uplink_ports},
            "message": f"Detected {len(uplink_ports)} multi-MAC trunk/uplink port(s); excluded from single-device port binding",
        })

    payload = {
        "source_vendor": source_vendor,
        "source_host": source_host,
        "collected_at": now.isoformat(),
        "counts": {k: len(v) for k, v in by_kind.items()},
        "sections": by_kind,
        "correlation": {
            "unique_macs": len(seen_macs),
            "matched_devices": matched_devices,
            "access_port_bindings": len(access_port_bindings),
            "uplink_ports": len(uplink_ports),
        },
        "access_port_bindings": access_port_bindings[:200],
        "uplink_ports": uplink_ports,
        "vlans": vlans,
        "poe_ports": poe_ports,
        "findings": findings,
    }

    snap = db.get(IntegrationSnapshot, "l2_latest")
    if snap is None:
        db.add(IntegrationSnapshot(source="l2_latest", payload_json=payload, updated_at=now))
    else:
        snap.payload_json = payload
        snap.updated_at = now
    db.flush()
    return payload
