"""Read-only Network Segmentation Audit engine."""

from __future__ import annotations

from datetime import datetime, timezone
import ipaddress
import threading
from uuid import uuid4

from sqlalchemy.orm import Session

from app.models.network_agent import IntegrationSnapshot


class SegmentationAuditStore:
    def __init__(self) -> None:
        self._lock = threading.RLock()
        self._findings: list[dict] = []

    def reset(self) -> None:
        with self._lock:
            self._findings.clear()

    def save_findings(self, findings: list[dict], db: Session | None = None) -> list[dict]:
        with self._lock:
            self._findings = list(findings)
            if db is not None:
                snap = db.get(IntegrationSnapshot, "segmentation_findings")
                if snap is None:
                    db.add(IntegrationSnapshot(key="segmentation_findings", payload_json={"findings": self._findings}))
                else:
                    snap.payload_json = {"findings": self._findings}
                db.flush()
            return list(self._findings)

    def list_findings(self, db: Session | None = None) -> list[dict]:
        with self._lock:
            if db is not None:
                snap = db.get(IntegrationSnapshot, "segmentation_findings")
                if snap is not None and isinstance(snap.payload_json, dict):
                    return list(snap.payload_json.get("findings", []))
            return list(self._findings)

    def resolve_finding(self, finding_id: str, db: Session | None = None) -> dict | None:
        with self._lock:
            items = self.list_findings(db=db)
            for item in items:
                if item["id"] == finding_id:
                    item["resolution_status"] = "resolved"
                    item["resolved_at"] = datetime.now(timezone.utc).isoformat()
                    self.save_findings(items, db=db)
                    return dict(item)
        return None


segmentation_store = SegmentationAuditStore()


def evaluate_segmentation(
    *,
    expected_vlans: list[dict],
    configured_vlans: list[int],
    observed_vlans: list[int],
    dhcp_networks: list[dict],
    hotspot_hosts: list[dict],
    management_cidr: str | None = None,
    expected_ssids: dict[str, int] | None = None,
    observed_aps: list[dict] | None = None,
    db: Session | None = None,
) -> list[dict]:
    """Evaluate segmentation gaps without mutating network configuration."""
    now = datetime.now(timezone.utc).isoformat()
    findings: list[dict] = []
    configured_set = set(configured_vlans)
    observed_set = set(observed_vlans)

    for exp in expected_vlans:
        vid = exp.get("vlan_id")
        name = exp.get("name", f"VLAN {vid}")
        if vid is None:
            continue
        if vid not in configured_set and vid not in observed_set:
            findings.append(
                {
                    "id": str(uuid4()),
                    "finding_type": "missing_vlan",
                    "severity": "high",
                    "classification": "Expected VLAN",
                    "summary": f"Expected VLAN {vid} ({name}) is neither configured nor observed",
                    "evidence": {"expected_vlan": vid, "configured_vlans": sorted(configured_set)},
                    "first_seen": now,
                    "last_seen": now,
                    "resolution_status": "open",
                }
            )
        elif vid in configured_set and vid not in observed_set:
            findings.append(
                {
                    "id": str(uuid4()),
                    "finding_type": "unobserved_vlan",
                    "severity": "info",
                    "classification": "Insufficient evidence",
                    "summary": f"Configured VLAN {vid} ({name}) has no live observed traffic/ports",
                    "evidence": {"configured_vlan": vid, "observed_vlans": sorted(observed_set)},
                    "first_seen": now,
                    "last_seen": now,
                    "resolution_status": "open",
                }
            )

    if expected_ssids and observed_aps:
        for ap in observed_aps:
            for ssid in ap.get("ssids", []):
                exp_vlan = expected_ssids.get(ssid)
                ap_vlan = ap.get("vlan_id")
                if exp_vlan is not None and ap_vlan is not None and exp_vlan != ap_vlan:
                    findings.append(
                        {
                            "id": str(uuid4()),
                            "finding_type": "ssid_vlan_mismatch",
                            "severity": "high",
                            "classification": "Observed VLAN",
                            "summary": f"SSID '{ssid}' on AP {ap.get('name') or ap.get('mac_address')} uses VLAN {ap_vlan} instead of {exp_vlan}",
                            "evidence": {"ssid": ssid, "expected_vlan": exp_vlan, "observed_vlan": ap_vlan},
                            "first_seen": now,
                            "last_seen": now,
                            "resolution_status": "open",
                        }
                    )

    if management_cidr:
        mgmt_net = ipaddress.IPv4Network(management_cidr, strict=False)
        for lease in dhcp_networks:
            ip_str = lease.get("ip")
            role = (lease.get("role") or "client").lower()
            if not ip_str:
                continue
            try:
                addr = ipaddress.IPv4Address(ip_str)
            except ValueError:
                continue
            if addr in mgmt_net and role == "guest_client":
                findings.append(
                    {
                        "id": str(uuid4()),
                        "finding_type": "client_in_management_network",
                        "severity": "critical",
                        "classification": "DHCP network",
                        "summary": f"Guest client {ip_str} received lease in management CIDR {management_cidr}",
                        "evidence": {"ip": ip_str, "management_cidr": management_cidr, "mac": lease.get("mac")},
                        "first_seen": now,
                        "last_seen": now,
                        "resolution_status": "open",
                    }
                )

    for hs in hotspot_hosts:
        if hs.get("bypassed") and hs.get("authorized") is False:
            findings.append(
                {
                    "id": str(uuid4()),
                    "finding_type": "hotspot_bypass",
                    "severity": "medium",
                    "classification": "HotSpot association",
                    "summary": f"HotSpot bypass observed for host {hs.get('ip') or hs.get('mac')}",
                    "evidence": hs,
                    "first_seen": now,
                    "last_seen": now,
                    "resolution_status": "open",
                }
            )

    return segmentation_store.save_findings(findings, db=db)
