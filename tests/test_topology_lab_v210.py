"""Isolated Topology Lab regression tests covering synthetic MikroTik, ORIGO, outages, port move, and stale evidence."""

from datetime import datetime, timedelta, timezone

from fastapi.testclient import TestClient

from app.database import SessionLocal
from app.main import app
from app.repositories.devices import upsert_device
from app.services.switch_correlation import correlate_switch_observations
from app.services.topology_lab import (
    build_synthetic_origo_observations,
    seed_topology_lab_scenario,
)


def test_topology_lab_full_synthetic_scenarios():
    client = TestClient(app)

    with SessionLocal() as db:
        summary = seed_topology_lab_scenario(db)
        sw2_id = summary["devices"]["192.0.2.11"]
        phone_id = summary["devices"]["192.0.2.101"]

    # 1. Verify MikroTik and L2 snapshots are populated
    mk = client.get("/api/integration-sdk/mikrotik/latest")
    assert mk.status_code == 200
    assert mk.json()["available"] is True

    l2 = client.get("/api/integration-sdk/l2/latest")
    assert l2.status_code == 200
    l2_snap = l2.json()["snapshot"]
    assert l2_snap["correlation"]["access_port_bindings"] >= 2
    assert l2_snap["correlation"]["uplink_ports"] >= 1

    # 2. Verify stale neighbor filtering vs include_stale=true
    topo_fresh = client.get("/api/topology/graph?include_stale=false").json()
    topo_all = client.get("/api/topology/graph?include_stale=true").json()
    assert len(topo_all["links"]) >= len(topo_fresh["links"])

    # 3. Verify offline agent freshness reports agent_unavailable (not offline)
    states = {d["device_id"]: d["state"] for d in summary["freshness"]["devices"]}
    assert states[sw2_id] == "agent_unavailable"

    # 4. Simulate endpoint port movement (Gi1/0/3 -> Gi1/0/8) + IP change preserving MAC identity
    now = datetime.now(timezone.utc) + timedelta(minutes=1)
    with SessionLocal() as db:
        correlate_switch_observations(
            db,
            build_synthetic_origo_observations(phone_port="Gi1/0/8", now=now),
            source_vendor="origo",
            source_host="192.0.2.10",
        )
        moved = upsert_device(
            db,
            {
                "ip": "192.0.2.109",
                "mac": "00:11:22:33:44:a1",
                "hostname": "fanvil-lab-101",
                "vendor": "Fanvil",
                "status": "online",
            },
        )
        db.commit()
        assert moved.id == phone_id

    l2_after = client.get("/api/integration-sdk/l2/latest").json()["snapshot"]
    ports = {b["mac"]: b["port"] for b in l2_after["access_port_bindings"]}
    assert ports["00:11:22:33:44:a1"] == "Gi1/0/8"

    ip_hist = client.get(f"/api/devices/{phone_id}/ip-history").json()
    assert ip_hist["total"] >= 1

    chains_resp = client.get("/api/topology/chains")
    assert chains_resp.status_code == 200
    chains_data = chains_resp.json()
    assert chains_data["total"] >= 1
    assert any(c.get("source") == "lldp" and c.get("switch_port") for c in chains_data["chains"])
