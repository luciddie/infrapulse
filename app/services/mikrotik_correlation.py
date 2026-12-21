"""Device correlation and segmentation audit enrichment from MikroTik observations."""
from datetime import datetime, timezone
import ipaddress
import re
from typing import Any

from sqlalchemy import select
from sqlalchemy.orm import Session

from app.models.device import Device
from app.models.device_ip_history import DeviceIpHistory
from app.models.network_agent import IntegrationSnapshot

_MAC_RE = re.compile(r"^[0-9a-f]{2}(:[0-9a-f]{2}){5}$")


def normalize_mac(raw: str | None) -> str | None:
    if not raw:
        return None
    cleaned = re.sub(r"[^0-9a-fA-F]", "", raw).lower()
    if len(cleaned) != 12:
        return None
    formatted = ":".join(cleaned[i : i + 2] for i in range(0, 12, 2))
    return formatted if _MAC_RE.match(formatted) else None


def _extract_ip(raw: str | None) -> str | None:
    if not raw:
        return None
    candidate = raw.strip().split("/")[0]
    try:
        return str(ipaddress.IPv4Address(candidate))
    except ValueError:
        return None


def correlate_mikrotik_observations(
    db: Session,
    observations: list[dict[str, Any]],
    *,
    source_host: str,
    management_cidr: str = "192.168.0.0/20",
) -> dict[str, Any]:
    now = datetime.now(timezone.utc)
    by_kind: dict[str, list[dict[str, Any]]] = {}
    for obs in observations:
        kind = str(obs.get("kind") or "")
        data = obs.get("data")
        if kind and isinstance(data, dict):
            by_kind.setdefault(kind, []).append(data)

    # Gather MAC -> IP / hostname evidence from ARP & DHCP & Bridge hosts
    ip_to_macs: dict[str, set[str]] = {}
    mac_to_ip: dict[str, str] = {}
    mac_to_hostname: dict[str, str] = {}

    for arp in by_kind.get("arp_entry", []):
        ip = _extract_ip(arp.get("address"))
        mac = normalize_mac(arp.get("mac-address") or arp.get("mac_address"))
        if ip and mac:
            ip_to_macs.setdefault(ip, set()).add(mac)
            mac_to_ip[mac] = ip

    for lease in by_kind.get("dhcp_lease", []):
        ip = _extract_ip(lease.get("address") or lease.get("active-address"))
        mac = normalize_mac(lease.get("mac-address") or lease.get("active-mac-address"))
        host_name = str(lease.get("host-name") or lease.get("hostname") or "").strip()
        if mac and ip:
            ip_to_macs.setdefault(ip, set()).add(mac)
            mac_to_ip.setdefault(mac, ip)
        if mac and host_name:
            mac_to_hostname[mac] = host_name[:255]

    for bh in by_kind.get("bridge_host", []):
        mac = normalize_mac(bh.get("mac-address") or bh.get("mac_address"))
        # Note: bridge_host interface is L2 bridge observation, not a confirmed physical switch port
        if mac and mac not in mac_to_ip:
            mac_to_ip.setdefault(mac, "")

    matched_devices = 0
    created_devices = 0
    ip_changes = 0

    for mac, observed_ip in mac_to_ip.items():
        if not observed_ip:
            continue
        dev = db.scalar(select(Device).where(Device.mac_address == mac))
        if dev is None:
            dev = db.scalar(select(Device).where(Device.ip_address == observed_ip))
        if dev is None:
            dev = Device(
                ip_address=observed_ip,
                mac_address=mac,
                hostname=mac_to_hostname.get(mac),
                status="online",
                last_seen=now,
            )
            db.add(dev)
            db.flush()
            created_devices += 1
        else:
            matched_devices += 1
            if dev.ip_address != observed_ip:
                for prev in db.scalars(
                    select(DeviceIpHistory).where(
                        DeviceIpHistory.device_id == dev.id,
                        DeviceIpHistory.is_current.is_(True),
                    )
                ):
                    prev.is_current = False
                    prev.last_seen = now
                db.add(
                    DeviceIpHistory(
                        device_id=dev.id,
                        ip_address=observed_ip,
                        mac_address=mac,
                        is_current=True,
                        first_seen=now,
                        last_seen=now,
                    )
                )
                dev.ip_address = observed_ip
                ip_changes += 1
            if not dev.mac_address:
                dev.mac_address = mac
            # Preserve manual/existing metadata; only fill missing hostname
            if not dev.hostname and mac in mac_to_hostname:
                dev.hostname = mac_to_hostname[mac]
            dev.last_seen = now

    # Segmentation audit findings from MikroTik observations (missing data != violation)
    findings: list[dict[str, Any]] = []
    try:
        mgmt_net = ipaddress.IPv4Network(management_cidr, strict=False)
    except ValueError:
        mgmt_net = ipaddress.IPv4Network("192.168.0.0/20")

    for ip, macs in ip_to_macs.items():
        if len(macs) > 1:
            findings.append({
                "kind": "conflicting_mac_ip_evidence",
                "severity": "high",
                "confidence": "confirmed",
                "source": f"mikrotik:{source_host}",
                "observed_at": now.isoformat(),
                "evidence": {"ip": ip, "macs": sorted(macs)},
                "message": f"IP {ip} observed with {len(macs)} distinct MAC addresses",
            })

    configured_vlans = {
        str(v.get("vlan-id") or v.get("vlan_id"))
        for v in by_kind.get("vlan", [])
        if v.get("vlan-id") or v.get("vlan_id")
    }
    observed_vlans = {
        str(b.get("vid"))
        for b in by_kind.get("bridge_host", [])
        if b.get("vid")
    }
    if configured_vlans and observed_vlans:
        unmatched = observed_vlans - configured_vlans
        if unmatched:
            findings.append({
                "kind": "vlan_configuration_mismatch",
                "severity": "medium",
                "confidence": "observed",
                "source": f"mikrotik:{source_host}",
                "observed_at": now.isoformat(),
                "evidence": {
                    "configured_vlans": sorted(configured_vlans),
                    "observed_vlans": sorted(observed_vlans),
                    "unmatched_observed": sorted(unmatched),
                },
                "message": f"Observed bridge VLANs {sorted(unmatched)} not present in configured VLAN interfaces",
            })

    for hs in by_kind.get("hotspot_host", []) + by_kind.get("hotspot_active", []):
        ip = _extract_ip(hs.get("address"))
        if ip and ipaddress.IPv4Address(ip) in mgmt_net:
            findings.append({
                "kind": "unexpected_management_network_client",
                "severity": "high",
                "confidence": "observed",
                "source": f"mikrotik:{source_host}",
                "observed_at": now.isoformat(),
                "evidence": {"ip": ip, "mac": hs.get("mac-address"), "management_cidr": str(mgmt_net)},
                "message": f"HotSpot client {ip} observed inside management network {mgmt_net}",
            })

    if not by_kind.get("arp_entry") and not by_kind.get("dhcp_lease"):
        findings.append({
            "kind": "missing_observations",
            "severity": "info",
            "confidence": "insufficient_evidence",
            "source": f"mikrotik:{source_host}",
            "observed_at": now.isoformat(),
            "evidence": {"sections_present": sorted(by_kind.keys())},
            "message": "ARP and DHCP lease observations were not returned; skipping subnet correlation",
        })

    snapshot_payload = {
        "source_host": source_host,
        "collected_at": now.isoformat(),
        "counts": {k: len(v) for k, v in by_kind.items()},
        "sections": by_kind,
        "correlation": {
            "matched_devices": matched_devices,
            "created_devices": created_devices,
            "ip_changes": ip_changes,
        },
        "vlans": {
            "configured": sorted(configured_vlans),
            "observed": sorted(observed_vlans),
        },
        "segmentation_findings": findings,
    }
    snap = db.get(IntegrationSnapshot, "mikrotik_latest")
    if snap is None:
        snap = IntegrationSnapshot(key="mikrotik_latest", payload_json=snapshot_payload, updated_at=now)
        db.add(snap)
    else:
        snap.payload_json = snapshot_payload
        snap.updated_at = now
    db.flush()
    return snapshot_payload
