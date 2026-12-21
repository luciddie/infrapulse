"""Tests for v2.2.0 Stage 4: Topology-aware Network Diagnostics & Event Timeline."""

from datetime import datetime, timedelta, timezone
from uuid import uuid4

from fastapi.testclient import TestClient

from app.database import SessionLocal
from app.main import app
from app.models.device import Device
from app.models.device_event import DeviceEvent
from app.models.incident import Incident
from app.models.topology import NeighborObservation, NetworkInterface


def test_topology_diagnostics_correlation_dependencies_and_timeline():
    now = datetime.now(timezone.utc)
    with SessionLocal() as db:
        sw = Device(device_uid=uuid4(), ip_address="192.0.2.90", hostname="core-sw", status="offline")
        ap = Device(device_uid=uuid4(), ip_address="192.0.2.91", hostname="ap-floor1", status="offline")
        db.add_all([sw, ap])
        db.flush()

        iface = NetworkInterface(
            device_id=sw.id,
            collector="lldp",
            interface_key="Gi1/0/1",
            name="Gi1/0/1",
            admin_status="up",
            oper_status="down",
        )
        db.add(iface)
        db.flush()

        db.add(
            NeighborObservation(
                local_interface_id=iface.id,
                protocol="lldp",
                remote_chassis_id="00:11:22:33:44:91",
                remote_port_id="eth0",
                remote_system_name="ap-floor1",
                remote_device_id=ap.id,
                expires_at=now + timedelta(hours=1),
            )
        )
        db.add_all([
            Incident(device_id=sw.id, status="open", severity="critical", reason="Switch unreachable", started_at=now - timedelta(minutes=10)),
            Incident(device_id=ap.id, status="open", severity="warning", reason="AP unreachable", started_at=now - timedelta(minutes=9)),
            DeviceEvent(device_id=sw.id, event_type="DEVICE_OFFLINE", source="monitor", details={"reason": "timeout"}, created_at=now - timedelta(minutes=10)),
        ])
        db.commit()
        ap_uid = str(ap.device_uid)

    client = TestClient(app)

    # Global topology diagnostics
    res = client.get("/api/diagnostics/topology-analysis?hours=24")
    assert res.status_code == 200
    body = res.json()
    assert body["dependencies_count"] == 1
    assert len(body["correlations"]) == 2
    assert len(body["timeline"]) >= 3

    ap_corr = next(c for c in body["correlations"] if c["ip_address"] == "192.0.2.91")
    assert ap_corr["confidence"] == "high"
    assert "upstream outage" in ap_corr["hypothesis"].lower()
    assert len(ap_corr["evidence"]) >= 2

    # Scoped to ap_uid
    scoped = client.get(f"/api/diagnostics/topology-analysis?device_uid={ap_uid}")
    assert scoped.status_code == 200
    assert len(scoped.json()["correlations"]) == 1
