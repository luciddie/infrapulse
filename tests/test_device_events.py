from fastapi.testclient import TestClient
from pydantic import SecretStr
from sqlalchemy import select

from app.config import settings
from app.database import SessionLocal
from app.main import app
from app.models.device_event import DeviceEvent
from app.repositories.devices import upsert_device
from app.services import health_checker

client = TestClient(app)


def test_discovery_changes_and_deduplication(monkeypatch):
    monkeypatch.setattr(settings, "api_auth_enabled", False)
    first = {"ip": "192.0.2.10", "mac": "00:11:22:33:44:55", "hostname": "old"}
    second = {**first, "ip": "192.0.2.11", "hostname": "new"}
    with SessionLocal.begin() as db:
        device = upsert_device(db, first)
        device_id = device.id
        uid = str(device.device_uid)
        assert upsert_device(db, second).id == device_id
        upsert_device(db, second)
    response = client.get(f"/api/devices/{device_id}/events")
    assert response.status_code == 200
    events = response.json()["events"]
    assert sorted(e["event_type"] for e in events) == [
        "DEVICE_DISCOVERED", "HOSTNAME_CHANGED", "IP_CHANGED"
    ]
    assert all(e["device_uid"] == uid for e in events)
    filtered = client.get("/api/events", params={"event_type": "IP_CHANGED", "device_id": device_id}).json()
    assert filtered["total"] == 1
    assert filtered["events"][0]["details"] == {"before": first["ip"], "after": second["ip"]}
    page = client.get("/api/events?limit=1&offset=1").json()
    assert page["total"] == 3
    assert page["events"] == events[1:2]
    assert client.get("/api/events?limit=201").status_code == 422
    assert client.get("/api/events?event_type=INVALID").status_code == 422
    assert client.get("/api/devices/999999/events").status_code == 404


def test_conflict_does_not_replace_mac_or_repeat():
    with SessionLocal.begin() as db:
        device = upsert_device(db, {"ip": "192.0.2.20", "mac": "00:11:22:33:44:01"})
        for _ in range(2):
            upsert_device(db, {"ip": device.ip_address, "mac": "00:11:22:33:44:02"})
        assert device.mac_address == "00:11:22:33:44:01"
        events = db.scalars(select(DeviceEvent).where(DeviceEvent.event_type == "IP_CONFLICT")).all()
        assert len(events) == 1


def test_rollback_removes_events():
    with SessionLocal() as db:
        upsert_device(db, {"ip": "192.0.2.30"})
        db.flush()
        db.rollback()
        assert db.scalars(select(DeviceEvent)).all() == []


def test_monitoring_transitions(monkeypatch):
    monkeypatch.setattr(settings, "network_policy_enabled", False)
    monkeypatch.setattr(health_checker, "notify_incident", lambda *args: None)
    with SessionLocal.begin() as db:
        device_id = upsert_device(db, {"ip": "192.0.2.40"}).id
    for status in ("offline", "offline", "online", "online"):
        monkeypatch.setattr(health_checker, "ping_host", lambda ip: {
            "ip": ip, "status": status, "latency_ms": None,
            "latency_upper_bound_ms": None, "error": None,
        })
        health_checker.check_device(device_id)
    with SessionLocal() as db:
        events = db.scalars(select(DeviceEvent).where(DeviceEvent.source == "monitoring").order_by(DeviceEvent.id)).all()
        assert [e.event_type for e in events] == ["DEVICE_OFFLINE", "DEVICE_ONLINE"]


def test_event_api_requires_key(monkeypatch):
    monkeypatch.setattr(settings, "api_auth_enabled", True)
    key = "test-key-for-events-only-123456789"
    monkeypatch.setattr(settings, "api_key", SecretStr(key))
    for path in ("/api/events", "/api/devices/1/events"):
        assert client.get(path).status_code == 401
    assert client.get("/api/events", headers={"X-API-Key": key}).status_code == 200
