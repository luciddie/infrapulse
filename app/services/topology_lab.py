"""Isolated reproducible Topology Lab with synthetic RFC 5737 / TEST-NET data.

Never touches production/hotel databases unless explicitly invoked against an isolated test DB.
"""

from __future__ import annotations

from datetime import datetime, timedelta, timezone

from sqlalchemy import select
from sqlalchemy.orm import Session

from app.integrations.sdk import NormalizedObservation
from app.models.device import Device
from app.models.health_check import HealthCheck
from app.models.monitoring_policy import MonitoringPolicy
from app.models.network_agent import NetworkAgent
from app.models.topology import NeighborObservation, NetworkInterface
from app.repositories.devices import upsert_device
from app.services.incident_manager import process_health_check
from app.services.mikrotik_correlation import correlate_mikrotik_observations
from app.services.monitoring_scheduler import compute_monitoring_freshness
from app.services.switch_correlation import correlate_switch_observations


def build_synthetic_mikrotik_observations(now: datetime | None = None) -> list[dict]:
    ts = (now or datetime.now(timezone.utc)).isoformat()
    host = "192.0.2.1"
    items = [
        NormalizedObservation(
            kind="system_identity",
            source_vendor="mikrotik",
            source_host=host,
            observed_at=ts,
            provenance="synthetic_lab",
            data={"identity": "Lab-CCR2004", "version": "7.16", "board_name": "CCR2004-1G-12S+2XS"},
        ),
        NormalizedObservation(
            kind="vlan",
            source_vendor="mikrotik",
            source_host=host,
            observed_at=ts,
            provenance="synthetic_lab",
            data={"vlan_id": 10, "name": "MGMT", "interface": "bridge-core"},
        ),
        NormalizedObservation(
            kind="vlan",
            source_vendor="mikrotik",
            source_host=host,
            observed_at=ts,
            provenance="synthetic_lab",
            data={"vlan_id": 20, "name": "VOICE", "interface": "bridge-core"},
        ),
        NormalizedObservation(
            kind="arp_entry",
            source_vendor="mikrotik",
            source_host=host,
            observed_at=ts,
            provenance="synthetic_lab",
            data={"address": "192.0.2.10", "mac_address": "00:11:22:33:44:10", "interface": "sfp-sfpplus1"},
        ),
        NormalizedObservation(
            kind="dhcp_lease",
            source_vendor="mikrotik",
            source_host=host,
            observed_at=ts,
            provenance="synthetic_lab",
            data={
                "address": "192.0.2.50",
                "mac_address": "00:11:22:33:44:50",
                "host_name": "cudy-ap-lab-1",
                "status": "bound",
            },
        ),
        NormalizedObservation(
            kind="dhcp_lease",
            source_vendor="mikrotik",
            source_host=host,
            observed_at=ts,
            provenance="synthetic_lab",
            data={
                "address": "192.0.2.101",
                "mac_address": "00:11:22:33:44:a1",
                "host_name": "fanvil-lab-101",
                "status": "bound",
            },
        ),
        NormalizedObservation(
            kind="dhcp_lease",
            source_vendor="mikrotik",
            source_host=host,
            observed_at=ts,
            provenance="synthetic_lab",
            data={
                "address": "192.0.2.150",
                "mac_address": "00:11:22:33:44:f0",
                "host_name": "sber-tv-lab-1",
                "status": "bound",
            },
        ),
    ]
    return [obs.to_dict() for obs in items]


def build_synthetic_origo_observations(
    *,
    phone_port: str = "Gi1/0/3",
    now: datetime | None = None,
) -> list[dict]:
    ts = (now or datetime.now(timezone.utc)).isoformat()
    sw1 = "192.0.2.10"
    sw2 = "192.0.2.11"
    items = [
        NormalizedObservation(
            kind="lldp_neighbor",
            source_vendor="origo",
            source_host=sw1,
            observed_at=ts,
            provenance="synthetic_lab",
            data={
                "local_port": "Te1/0/1",
                "remote_chassis_id": "00:11:22:33:44:01",
                "remote_port": "sfp-sfpplus1",
                "remote_system_name": "Lab-CCR2004",
                "remote_management_ip": "192.0.2.1",
            },
        ),
        NormalizedObservation(
            kind="lldp_neighbor",
            source_vendor="origo",
            source_host=sw1,
            observed_at=ts,
            provenance="synthetic_lab",
            data={
                "local_port": "Te1/0/2",
                "remote_chassis_id": "00:11:22:33:44:11",
                "remote_port": "Te1/0/1",
                "remote_system_name": "ORIGO-SW-ACCESS-2",
                "remote_management_ip": sw2,
            },
        ),
        NormalizedObservation(
            kind="fdb_entry",
            source_vendor="origo",
            source_host=sw1,
            observed_at=ts,
            provenance="synthetic_lab",
            data={"port": "Te1/0/2", "mac_address": "00:11:22:33:44:20", "vlan_id": 10},
        ),
        NormalizedObservation(
            kind="fdb_entry",
            source_vendor="origo",
            source_host=sw1,
            observed_at=ts,
            provenance="synthetic_lab",
            data={"port": "Te1/0/2", "mac_address": "00:11:22:33:44:30", "vlan_id": 20},
        ),
        NormalizedObservation(
            kind="fdb_entry",
            source_vendor="origo",
            source_host=sw2,
            observed_at=ts,
            provenance="synthetic_lab",
            data={"port": "Gi1/0/1", "mac_address": "00:11:22:33:44:50", "vlan_id": 10},
        ),
        NormalizedObservation(
            kind="fdb_entry",
            source_vendor="origo",
            source_host=sw2,
            observed_at=ts,
            provenance="synthetic_lab",
            data={"port": phone_port, "mac_address": "00:11:22:33:44:a1", "vlan_id": 20},
        ),
        NormalizedObservation(
            kind="fdb_entry",
            source_vendor="origo",
            source_host=sw2,
            observed_at=ts,
            provenance="synthetic_lab",
            data={"port": "Gi1/0/5", "mac_address": "00:11:22:33:44:f0", "vlan_id": 30},
        ),
    ]
    return [obs.to_dict() for obs in items]


def seed_topology_lab_scenario(db: Session) -> dict:
    """Seed an isolated synthetic Topology Lab in the provided test DB session."""
    now = datetime.now(timezone.utc)
    seed_devices = [
        {"ip": "192.0.2.1", "mac": "00:11:22:33:44:01", "hostname": "Lab-CCR2004", "vendor": "MikroTik", "status": "online"},
        {"ip": "192.0.2.10", "mac": "00:11:22:33:44:10", "hostname": "ORIGO-SW-CORE-1", "vendor": "ORIGO", "status": "online"},
        {"ip": "192.0.2.11", "mac": "00:11:22:33:44:11", "hostname": "ORIGO-SW-ACCESS-2", "vendor": "ORIGO", "status": "online"},
        {"ip": "192.0.2.20", "mac": "00:11:22:33:44:20", "hostname": "proxmox-lab-1", "vendor": "Supermicro", "status": "online"},
        {"ip": "192.0.2.50", "mac": "00:11:22:33:44:50", "hostname": "cudy-ap-lab-1", "vendor": "Cudy", "status": "online"},
        {"ip": "192.0.2.101", "mac": "00:11:22:33:44:a1", "hostname": "fanvil-lab-101", "vendor": "Fanvil", "status": "online"},
        {"ip": "192.0.2.150", "mac": "00:11:22:33:44:f0", "hostname": "sber-tv-lab-1", "vendor": "Sber", "status": "online"},
    ]
    created: dict[str, Device] = {}
    for item in seed_devices:
        d = upsert_device(db, item)
        created[item["ip"]] = d

    created["192.0.2.1"].category = "Router"
    created["192.0.2.10"].category = "Managed Switch"
    created["192.0.2.11"].category = "Managed Switch"
    created["192.0.2.20"].category = "Server"
    created["192.0.2.50"].category = "Access Point"
    created["192.0.2.101"].category = "IP Phone"
    created["192.0.2.150"].category = "Smart TV"
    db.flush()

    mk_res = correlate_mikrotik_observations(
        db,
        build_synthetic_mikrotik_observations(now),
        source_host="192.0.2.1",
        management_cidr="192.0.2.0/24",
    )
    l2_res = correlate_switch_observations(
        db,
        build_synthetic_origo_observations(now=now),
        source_vendor="origo",
        source_host="192.0.2.10",
    )

    iface_core = db.scalar(
        select(NetworkInterface).where(
            NetworkInterface.device_id == created["192.0.2.10"].id,
            NetworkInterface.collector == "lldp",
            NetworkInterface.interface_key == "Te1/0/2",
        )
    )
    if iface_core is None:
        iface_core = NetworkInterface(
            device_id=created["192.0.2.10"].id,
            collector="lldp",
            interface_key="Te1/0/2",
            name="Te1/0/2",
            admin_status="up",
            oper_status="up",
        )
        db.add(iface_core)
    else:
        iface_core.admin_status = "up"
        iface_core.oper_status = "up"

    iface_access = db.scalar(
        select(NetworkInterface).where(
            NetworkInterface.device_id == created["192.0.2.11"].id,
            NetworkInterface.collector == "lldp",
            NetworkInterface.interface_key == "Gi1/0/3",
        )
    )
    if iface_access is None:
        iface_access = NetworkInterface(
            device_id=created["192.0.2.11"].id,
            collector="lldp",
            interface_key="Gi1/0/3",
            name="Gi1/0/3",
            admin_status="up",
            oper_status="up",
        )
        db.add(iface_access)
    else:
        iface_access.admin_status = "up"
        iface_access.oper_status = "up"
    db.flush()

    nbr_core = db.scalar(
        select(NeighborObservation).where(
            NeighborObservation.local_interface_id == iface_core.id,
            NeighborObservation.protocol == "lldp",
            NeighborObservation.remote_chassis_id == "00:11:22:33:44:11",
            NeighborObservation.remote_port_id == "Te1/0/1",
        )
    )
    if nbr_core is None:
        db.add(
            NeighborObservation(
                local_interface_id=iface_core.id,
                protocol="lldp",
                remote_chassis_id="00:11:22:33:44:11",
                remote_port_id="Te1/0/1",
                remote_device_id=created["192.0.2.11"].id,
                expires_at=now + timedelta(hours=1),
            )
        )
    else:
        nbr_core.remote_device_id = created["192.0.2.11"].id
        nbr_core.expires_at = now + timedelta(hours=1)

    nbr_access = db.scalar(
        select(NeighborObservation).where(
            NeighborObservation.local_interface_id == iface_access.id,
            NeighborObservation.protocol == "fdb",
            NeighborObservation.remote_chassis_id == "00:11:22:33:44:a1",
            NeighborObservation.remote_port_id == "eth0",
        )
    )
    if nbr_access is None:
        db.add(
            NeighborObservation(
                local_interface_id=iface_access.id,
                protocol="fdb",
                remote_chassis_id="00:11:22:33:44:a1",
                remote_port_id="eth0",
                remote_device_id=created["192.0.2.101"].id,
                expires_at=now - timedelta(minutes=10),
            )
        )
    else:
        nbr_access.remote_device_id = created["192.0.2.101"].id
        nbr_access.expires_at = now - timedelta(minutes=10)

    agent = db.scalar(select(NetworkAgent).where(NetworkAgent.name == "topology-lab-agent"))
    if agent is None:
        agent = NetworkAgent(
            name="topology-lab-agent",
            token_hash="lab-token-hash-only",
            status="offline",
            last_heartbeat_at=now - timedelta(minutes=15),
        )
        db.add(agent)
    else:
        agent.status = "offline"
        agent.last_heartbeat_at = now - timedelta(minutes=15)
    db.flush()

    policy = db.scalar(select(MonitoringPolicy).where(MonitoringPolicy.name == "Lab Core 60s"))
    if policy is None:
        policy = MonitoringPolicy(
            name="Lab Core 60s",
            agent_id=agent.id,
            interval_seconds=60,
            device_ids_json=[created["192.0.2.1"].id, created["192.0.2.11"].id],
        )
        db.add(policy)
    else:
        policy.agent_id = agent.id
        policy.device_ids_json = [created["192.0.2.1"].id, created["192.0.2.11"].id]
    db.flush()

    for dev in (created["192.0.2.11"], created["192.0.2.50"]):
        dev.status = "offline"
        recent_check = db.scalar(
            select(HealthCheck.id).where(
                HealthCheck.device_id == dev.id,
                HealthCheck.checked_at >= now - timedelta(minutes=5),
            ).limit(1)
        )
        if recent_check is None:
            for _ in range(3):
                db.add(HealthCheck(device_id=dev.id, status="no_response", latency_ms=None))
            db.flush()
            process_health_check(db, dev.id, "no_response")

    freshness = compute_monitoring_freshness(db, limit=50)
    db.commit()

    return {
        "devices": {k: v.id for k, v in created.items()},
        "mikrotik": mk_res,
        "l2": l2_res,
        "freshness": freshness,
    }
