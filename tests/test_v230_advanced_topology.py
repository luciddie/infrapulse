"""Phase 3B Advanced Network Topology tests: 5 layers, 6 groupings, site isolation, RCA overlays, export, and 500-10000 scale."""

from __future__ import annotations

from datetime import datetime, timedelta, timezone
import time
from uuid import uuid4

from fastapi.testclient import TestClient
import pytest
from sqlalchemy import insert

from app.database import SessionLocal
from app.main import app
from app.models.device import Device
from app.models.incident import Incident
from app.models.site import Site
from app.models.topology import NeighborObservation, NetworkInterface
from app.services.advanced_topology import build_layered_topology

client = TestClient(app)


def test_layered_topology_layers_grouping_site_isolation_and_export(clean_database):
    now = datetime.now(timezone.utc)
    future = now + timedelta(hours=2)
    with SessionLocal() as db:
        s1 = Site(code=f"s1-{uuid4().hex[:6]}", name="North Campus")
        s2 = Site(code=f"s2-{uuid4().hex[:6]}", name="South Campus")
        db.add_all([s1, s2])
        db.flush()

        # Identical IP on two different sites
        d1 = Device(device_uid=uuid4(), site_id=s1.id, ip_address="192.168.100.1", hostname="north-core", category="switch", status="offline")
        d2 = Device(device_uid=uuid4(), site_id=s1.id, ip_address="192.168.100.10", hostname="north-ap", category="access_point", status="offline")
        d3 = Device(device_uid=uuid4(), site_id=s2.id, ip_address="192.168.100.1", hostname="south-core", category="switch", status="online")
        db.add_all([d1, d2, d3])
        db.flush()

        iface = NetworkInterface(device_id=d1.id, collector="lldp", interface_key="eth1", name="ether1", admin_status="up", oper_status="up")
        db.add(iface)
        db.flush()
        db.add(
            NeighborObservation(
                local_interface_id=iface.id,
                protocol="lldp",
                remote_chassis_id="ap-10",
                remote_port_id="eth0",
                remote_system_name="north-ap",
                remote_device_id=d2.id,
                expires_at=future,
            )
        )
        db.add(Incident(device_id=d1.id, status="open", severity="critical", reason="Down", started_at=now))
        db.add(Incident(device_id=d2.id, status="open", severity="critical", reason="Down", started_at=now))
        db.commit()
        s1_id, d2_id = s1.id, d2.id

    for layer in ("sites", "physical", "l2", "l3", "dependencies"):
        res = client.get(f"/api/topology/layers?layer={layer}&site_id={s1_id}&focus_device_id={d2_id}")
        assert res.status_code == 200
        body = res.json()
        assert body["layer"] == layer
        labels = {n["label"] for n in body["nodes"]}
        assert "south-core" not in labels

    res_exp = client.get(f"/api/topology/export?layer=dependencies&group_by=subnet&site_id={s1_id}")
    assert res_exp.status_code == 200
    assert res_exp.json()["total_devices"] == 2
    assert any(n.get("is_rca_root") for n in res_exp.json()["nodes"])


@pytest.mark.parametrize("scale", [500, 1000, 5000, 10000])
def test_layered_topology_scale_projection(clean_database, scale: int):
    with SessionLocal() as db:
        site = Site(code=f"scale-{scale}-{uuid4().hex[:4]}", name=f"Scale {scale}")
        db.add(site)
        db.flush()

        rows = [
            {
                "device_uid": uuid4(),
                "site_id": site.id,
                "ip_address": f"10.{(i >> 16) & 255}.{(i >> 8) & 255}.{i & 255}",
                "hostname": f"dev-{i}",
                "category": "switch" if i % 50 == 0 else "access_point",
                "status": "offline" if i % 100 == 0 else "online",
            }
            for i in range(1, scale + 1)
        ]
        db.execute(insert(Device), rows)
        db.commit()

        t0 = time.perf_counter()
        result = build_layered_topology(db, layer="l3", group_by="subnet", site_id=site.id, max_nodes=120)
        elapsed = time.perf_counter() - t0

        assert result["total_devices"] == scale
        assert result["visible_nodes"] <= 200
        assert result["hidden_nodes"] > 0
        assert elapsed < 10.0
