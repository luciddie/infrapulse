"""Deterministic RFC 5737 synthetic mock collector for MikroTik, ORIGO, and Cudy."""

from __future__ import annotations

from datetime import datetime, timezone

from app.integrations.sdk import NormalizedObservation


def collect_mock_observations(vendor: str, host: str) -> list[NormalizedObservation]:
    """Generate deterministic read-only synthetic observations without touching real networks."""
    now = datetime.now(timezone.utc).isoformat()
    if vendor == "mikrotik":
        return [
            NormalizedObservation(
                kind="system_info",
                source_vendor="mikrotik",
                source_host=host,
                observed_at=now,
                provenance="mock_readonly",
                data={"identity": "Lab-CCR2004-Mock", "version": "7.16.2", "board_name": "CCR2004-16G-2S+", "cpu_load": 7},
            ),
            NormalizedObservation(
                kind="arp_entry",
                source_vendor="mikrotik",
                source_host=host,
                observed_at=now,
                provenance="mock_readonly",
                data={"ip": "192.0.2.50", "mac": "00:11:22:33:44:50", "interface": "vlan10-mgmt"},
            ),
            NormalizedObservation(
                kind="dhcp_lease",
                source_vendor="mikrotik",
                source_host=host,
                observed_at=now,
                provenance="mock_readonly",
                data={"ip": "192.0.2.51", "mac": "00:11:22:33:44:51", "hostname": "lab-cudy-ap1", "server": "dhcp-mgmt"},
            ),
        ]
    if vendor == "origo":
        return [
            NormalizedObservation(
                kind="system_info",
                source_vendor="origo",
                source_host=host,
                observed_at=now,
                provenance="mock_readonly",
                data={"identity": "ORIGO-OS3152-Mock", "model": "OS3152P", "firmware": "2.4.1-lab"},
            ),
            NormalizedObservation(
                kind="fdb_entry",
                source_vendor="origo",
                source_host=host,
                observed_at=now,
                provenance="mock_readonly",
                data={"mac": "00:11:22:33:44:50", "port": "Gi1/0/12", "vlan": 10},
            ),
            NormalizedObservation(
                kind="lldp_neighbor",
                source_vendor="origo",
                source_host=host,
                observed_at=now,
                provenance="mock_readonly",
                data={"local_port": "Gi1/0/12", "remote_chassis_id": "00:11:22:33:44:50", "remote_port": "eth0", "remote_system_name": "lab-cudy-ap1"},
            ),
        ]
    if vendor == "cudy":
        return [
            NormalizedObservation(
                kind="wifi_controller",
                source_vendor="cudy",
                source_host=host,
                observed_at=now,
                provenance="mock_readonly",
                data={"controller": "Cudy-C200P-Mock", "managed_aps": 2, "ssids": ["Lab-Corp", "Lab-Guest"]},
            ),
            NormalizedObservation(
                kind="access_point",
                source_vendor="cudy",
                source_host=host,
                observed_at=now,
                provenance="mock_readonly",
                data={"ap_name": "lab-cudy-ap1", "ip": "192.0.2.50", "mac": "00:11:22:33:44:50", "model": "AP1300", "status": "online", "clients": 4},
            ),
        ]
    return [
        NormalizedObservation(
            kind="system_info",
            source_vendor=vendor,
            source_host=host,
            observed_at=now,
            provenance="mock_readonly",
            data={"identity": f"Mock-{vendor}", "status": "ok"},
        )
    ]
