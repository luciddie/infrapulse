"""Tests for v2.1.0 Stage 2: Incident Center workflow, correlation, maintenance suppression, and notifications."""

from datetime import datetime, timedelta, timezone
from uuid import uuid4

from fastapi.testclient import TestClient

from app.database import SessionLocal
from app.main import app
from app.models.device import Device
from app.models.health_check import HealthCheck
from app.models.maintenance import MaintenanceTarget, MaintenanceWindow
from app.models.topology import NeighborObservation, NetworkInterface
from app.services.incident_manager import process_health_check
from app.services.notifications_center import notification_center


def test_incident_center_workflow_maintenance_and_correlation():
    notification_center.reset()
    client = TestClient(app)

    with SessionLocal() as db:
        sw = Device(ip_address="192.0.2.90", hostname="lab-sw-1", category="Managed Switch", status="no_response")
        ap1 = Device(ip_address="192.0.2.101", hostname="lab-ap-1", category="Access Point", status="no_response")
        ap2 = Device(ip_address="192.0.2.102", hostname="lab-ap-2", category="Access Point", status="no_response")
        db.add_all([sw, ap1, ap2])
        db.flush()

        # Confirm L2 neighbor relationship: sw -> ap1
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
                remote_chassis_id="00:11:22:33:44:55",
                remote_port_id="eth0",
                remote_device_id=ap1.id,
                expires_at=datetime.now(timezone.utc) + timedelta(hours=1),
            )
        )

        # Put ap2 in active maintenance window
        now = datetime.now(timezone.utc)
        w_uid = uuid4()
        mw = MaintenanceWindow(
            window_uid=w_uid,
            created_at=now - timedelta(minutes=5),
            starts_at=now - timedelta(minutes=5),
            ends_at=now + timedelta(minutes=30),
            target_type="device",
            reason="Lab maintenance",
        )
        db.add(mw)
        db.flush()
        db.add(MaintenanceTarget(window_uid=w_uid, device_uid=ap2.device_uid))

        # Insert 3 consecutive failures for each device
        for dev in (sw, ap1, ap2):
            for _ in range(3):
                db.add(HealthCheck(device_id=dev.id, status="no_response", latency_ms=None))
        db.flush()

        assert process_health_check(db, sw.id, "no_response") == "opened"
        # Duplicate failure does not open a second incident
        assert process_health_check(db, sw.id, "no_response") is None
        assert process_health_check(db, ap1.id, "no_response") == "opened"
        assert process_health_check(db, ap2.id, "no_response") == "opened"
        db.commit()

        sw_id, ap1_id, ap2_id = sw.id, ap1.id, ap2.id

    # Summary & list filters
    summary = client.get("/api/incidents/summary").json()
    assert summary["open_incidents"] == 3
    assert summary["critical_open"] == 1
    assert summary["suppressed_open"] == 1

    crit = client.get("/api/incidents?severity=critical&status=open").json()
    assert crit["total"] == 1
    assert crit["incidents"][0]["device_id"] == sw_id

    # Correlated groups: ap1 -> sw has high confidence because sw also has an open incident
    corr = client.get("/api/incidents/correlated").json()
    assert corr["total_open"] == 3
    high_groups = [g for g in corr["groups"] if g["confidence"] == "high"]
    assert len(high_groups) == 1
    assert ap1_id in [d["device_id"] for d in high_groups[0]["affected_devices"]]

    # Operator acknowledge & resolve + history
    inc_id = crit["incidents"][0]["id"]
    ack = client.post(f"/api/incidents/{inc_id}/acknowledge", json={"note": "Checking uplink"}).json()
    assert ack["incident"]["acknowledged_by"] == "operator"
    assert ack["incident"]["operator_notes"] == "Checking uplink"

    res = client.post(f"/api/incidents/{inc_id}/resolve", json={"note": "Power restored"}).json()
    assert res["incident"]["status"] == "resolved"

    hist = client.get(f"/api/incidents/{inc_id}/history").json()
    actions = [h["action"] for h in hist["history"]]
    assert actions == ["created", "acknowledged", "resolved"]

    # Mock Telegram test delivery
    tg = client.post(
        "/api/notifications/test",
        json={
            "event_type": "device_offline",
            "channel": "telegram",
            "title": "Lab Test",
            "message": "Dry run",
            "dry_run": True,
        },
    )
    assert tg.status_code == 200
    assert tg.json()["notification"]["dry_run"] is True


def test_incident_actor_attribution_with_session_auth(monkeypatch):
    from pydantic import SecretStr

    from app.config import settings
    from app.models.incident import Incident

    with SessionLocal() as db:
        dev = Device(ip_address="10.99.0.10", hostname="core-test", status="offline")
        db.add(dev)
        db.flush()

        inc = Incident(device_id=dev.id, status="open", severity="warning", reason="Device offline")
        db.add(inc)
        db.commit()
        inc_id = inc.id

    monkeypatch.setattr(settings, "api_auth_enabled", True)
    monkeypatch.setattr(settings, "auth_bootstrap_token", SecretStr("test-bootstrap-setup-token-24chars"))
    with TestClient(app) as client:
        status_res = client.get("/api/auth/status")
        assert status_res.status_code == 200
        pre_csrf = status_res.json()["csrf_token"]
        setup_res = client.post(
            "/api/auth/setup",
            headers={"X-CSRF-Token": pre_csrf},
            json={
                "username": "netops",
                "display_name": "NetOps",
                "password": "StrongPassword123!",
                "setup_token": "test-bootstrap-setup-token-24chars",
            },
        )
        assert setup_res.status_code == 201
        csrf_token = setup_res.json()["csrf_token"]
        resp = client.post(
            f"/api/incidents/{inc_id}/acknowledge",
            json={"note": "Session ack"},
            headers={"X-CSRF-Token": csrf_token},
        )
        assert resp.status_code == 200
        assert resp.json()["incident"]["acknowledged_by"] == "netops"
