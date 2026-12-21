from fastapi.testclient import TestClient

from app.config import settings
from app.main import app
from app.services.notifications_center import notification_center


def test_notification_dedup_cooldown_and_maintenance_suppression():
    notification_center.reset()

    first = notification_center.dispatch(
        event_type="device_offline",
        channel="internal",
        title="Switch 192.168.4.90 offline",
        message="No response",
        dedup_key="sw-4-90",
        cooldown_seconds=300,
    )
    assert first["status"] == "recorded"

    second = notification_center.dispatch(
        event_type="device_offline",
        channel="internal",
        title="Switch 192.168.4.90 offline",
        message="Still no response",
        dedup_key="sw-4-90",
        cooldown_seconds=300,
    )
    assert second["status"] == "suppressed_cooldown"

    maint = notification_center.dispatch(
        event_type="device_offline",
        channel="internal",
        title="Switch 192.168.4.91 offline",
        message="Maint",
        dedup_key="sw-4-91",
        maintenance_active=True,
    )
    assert maint["status"] == "suppressed_maintenance"

    unconf = notification_center.dispatch(
        event_type="new_device",
        channel="telegram",
        title="New TV",
        message="Detected",
        dedup_key="tv-1",
    )
    assert unconf["status"] == "skipped_unconfigured"


def test_integrations_notifications_and_report_endpoints(monkeypatch):
    monkeypatch.setattr(settings, "network_policy_enabled", True)
    monkeypatch.setattr(settings, "allowed_networks", "192.168.0.0/20")
    notification_center.reset()

    client = TestClient(app)

    ch = client.get("/api/notifications/channels")
    assert ch.status_code == 200
    assert any(c["channel"] == "internal" for c in ch.json()["channels"])

    test_notif = client.post(
        "/api/notifications/test",
        json={"channel": "internal", "event_type": "device_offline", "dry_run": True},
    )
    assert test_notif.status_code == 200
    assert test_notif.json()["notification"]["status"] == "sent_dry_run"

    st = client.get("/api/integrations/status")
    assert st.status_code == 200
    assert st.json()["mikrotik"]["mode"] == "read_only"
    assert st.json()["origo"]["mode"] == "read_only_probe_required"

    allowed = client.post("/api/integrations/probe-readonly", json={"host": "192.168.1.1"})
    assert allowed.status_code == 200
    assert allowed.json()["policy_allowed"] is True

    denied = client.post("/api/integrations/probe-readonly", json={"host": "10.0.0.1"})
    assert denied.status_code == 403

    rep = client.get("/api/reports/hotel-summary")
    assert rep.status_code == 200
    assert rep.json()["deployment_profile"] == "generic"

    chains = client.get("/api/topology/chains")
    assert chains.status_code == 200
    assert "chains" in chains.json()

    from app import __version__

    sys_info = client.get("/api/system/info")
    assert sys_info.status_code == 200
    assert sys_info.json()["version"] == __version__
    assert "oui" in sys_info.json()

    assert st.json()["mikrotik"]["connection_status"] == "unconfigured"
    assert st.json()["origo"]["connection_status"] == "unconfigured"


def test_cudy_import_and_segmentation_audit():
    from app.database import SessionLocal
    from app.models.device import Device
    from app.services.cudy import cudy_store
    from app.services.segmentation_audit import segmentation_store

    cudy_store.reset()
    segmentation_store.reset()

    with SessionLocal() as db:
        db.add(
            Device(
                ip_address="192.168.7.10",
                mac_address="aa:bb:cc:dd:ee:10",
                status="online",
            )
        )
        db.commit()

    client = TestClient(app)
    imp = client.post(
        "/api/integrations/cudy/import",
        json={
            "aps": [
                {
                    "mac": "AA:BB:CC:DD:EE:10",
                    "ip": "192.168.7.10",
                    "name": "AP-Floor3-305",
                    "model": "AP1300",
                    "firmware": "2.1.0",
                    "ssids": ["Guest-WiFi"],
                    "vlan_id": 20,
                    "location": "Floor 3 / Room 305",
                    "floor": "3",
                    "online": True,
                }
            ]
        },
    )
    assert imp.status_code == 200
    assert imp.json()["imported_aps"] == 1
    assert imp.json()["matched_devices"] == 1
    assert imp.json()["enriched_locations"] == 1

    audit = client.post(
        "/api/segmentation/audit",
        json={
            "expected_vlans": [{"vlan_id": 30, "name": "TV-VLAN"}],
            "configured_vlans": [10, 20],
            "observed_vlans": [10, 20],
            "dhcp_networks": [{"ip": "192.168.1.55", "role": "guest_client", "mac": "aa:bb:cc:dd:ee:99"}],
            "hotspot_hosts": [{"ip": "192.168.20.44", "bypassed": True, "authorized": False}],
            "management_cidr": "192.168.0.0/22",
            "expected_ssids": {"Guest-WiFi": 50},
            "observed_aps": [{"name": "AP-Floor3-305", "ssids": ["Guest-WiFi"], "vlan_id": 20}],
        },
    )
    assert audit.status_code == 200
    findings = audit.json()["findings"]
    types = {f["finding_type"] for f in findings}
    assert {"missing_vlan", "ssid_vlan_mismatch", "client_in_management_network", "hotspot_bypass"}.issubset(types)

    first_id = findings[0]["id"]
    res = client.post(f"/api/segmentation/findings/{first_id}/resolve")
    assert res.status_code == 200
    assert res.json()["finding"]["resolution_status"] == "resolved"

    # Simulate process restart: clear in-memory caches and verify PostgreSQL persistence
    cudy_store.reset()
    segmentation_store.reset()
    cudy_persisted = client.get("/api/integrations/cudy/status").json()
    assert cudy_persisted["connection_status"] == "import-only"
    assert cudy_persisted["ap_count"] == 1
    seg_persisted = client.get("/api/segmentation/findings").json()
    assert seg_persisted["total"] == len(findings)
    assert any(f["id"] == first_id and f["resolution_status"] == "resolved" for f in seg_persisted["findings"])

    # Invalid management_cidr fails validation cleanly
    bad_audit = client.post("/api/segmentation/audit", json={"management_cidr": "not-a-cidr"})
    assert bad_audit.status_code == 422
