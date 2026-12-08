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
    assert rep.json()["hotel"] == "Cosmos Stay"

    chains = client.get("/api/topology/chains")
    assert chains.status_code == 200
    assert "chains" in chains.json()
