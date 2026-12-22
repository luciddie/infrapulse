"""Phase 1B Unified Infrastructure Change Stream tests."""

from datetime import datetime, timezone

from fastapi.testclient import TestClient

from app.config import settings
from app.database import SessionLocal
from app.main import app
from app.models.auth import User
from app.models.site import Site, UserSiteScope
from app.repositories.devices import upsert_device
from app.repositories.topology import upsert_interface, upsert_neighbor
from app.services.auth import hash_password
from app.services.change_detection import record_event
from app.services.change_stream import record_topology_link_changes

client = TestClient(app)


def test_unified_change_stream_flapping_and_topology_deltas(monkeypatch):
    monkeypatch.setattr(settings, "api_auth_enabled", True)
    monkeypatch.setattr(settings, "api_key", None)

    with SessionLocal.begin() as db:
        op_a = User(
            username="cs_op_a",
            display_name="CS Operator A",
            password_hash=hash_password("ChangePass123!"),
            role="operator",
            is_active=True,
        )
        site_a = Site(code="cs-alpha", name="CS Alpha")
        site_b = Site(code="cs-beta", name="CS Beta")
        db.add_all([op_a, site_a, site_b])
        db.flush()
        db.add(UserSiteScope(user_id=op_a.id, site_id=site_a.id))

        dev_a = upsert_device(db, {"ip": "192.0.2.31", "site_id": site_a.id, "hostname": "cs-sw-a"})
        dev_b = upsert_device(db, {"ip": "192.0.2.31", "site_id": site_b.id, "hostname": "cs-sw-b"})

        # Trigger flapping on dev_a (4 online/offline transitions)
        for ev in ("DEVICE_OFFLINE", "DEVICE_ONLINE", "DEVICE_OFFLINE", "DEVICE_ONLINE"):
            record_event(db, dev_a.id, ev, "monitoring", {"reason": "test"})

        # Topology LINK_APPEARED via upsert_neighbor + LINK_DISAPPEARED via record_topology_link_changes
        now = datetime.now(timezone.utc)
        iface = upsert_interface(
            db,
            device_id=dev_a.id,
            collector="lldp",
            interface_key="eth0",
            name="eth0",
            observed_at=now,
            admin_status="up",
            oper_status="up",
        )
        upsert_neighbor(
            db,
            local_interface_id=iface.id,
            protocol="lldp",
            remote_chassis_id="00:11:22:33:44:99",
            remote_port_id="Gi1/0/1",
            observed_at=now,
            expires_at=now,
            remote_system_name="core-uplink",
        )
        record_topology_link_changes(
            db,
            device_id=dev_a.id,
            site_id=site_a.id,
            previous_links={("eth0", "00:11:22:33:44:88", "Gi1/0/2")},
            current_links=set(),
            source="lldp",
        )
        db.flush()
        site_a_id = site_a.id
        site_b_id = site_b.id
        dev_a_id = dev_a.id
        dev_b_id = dev_b.id

    c = TestClient(app)
    csrf0 = c.get("/api/auth/status").json()["csrf_token"]
    assert c.post(
        "/api/auth/login",
        json={"username": "cs_op_a", "password": "ChangePass123!"},
        headers={"X-CSRF-Token": csrf0},
    ).status_code == 200

    # Operator A sees only Site A changes, including flapping and topology deltas
    r_all = c.get(f"/api/changes?site_id={site_a_id}")
    assert r_all.status_code == 200
    types = {item["event_type"] for item in r_all.json()["changes"]}
    assert "FLAPPING_DETECTED" in types
    assert "LINK_APPEARED" in types
    assert "LINK_DISAPPEARED" in types

    # Category + severity filters work
    r_flap = c.get("/api/changes?category=flapping&severity=warning")
    assert r_flap.status_code == 200
    assert r_flap.json()["total"] == 1

    # Device timeline returns dev_a changes, and dev_b is forbidden (403)
    assert c.get(f"/api/devices/{dev_a_id}/changes").status_code == 200
    assert c.get(f"/api/devices/{dev_b_id}/changes").status_code == 403
    assert c.get(f"/api/changes?site_id={site_b_id}").status_code == 403
