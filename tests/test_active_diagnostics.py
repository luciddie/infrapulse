from uuid import uuid4

import pytest
from fastapi.testclient import TestClient
from pydantic import SecretStr

from app.config import settings
from app.database import SessionLocal
from app.main import app
from app.models.device import Device
from app.models.service import Service
from app.models.health_check import HealthCheck
from app.models.service_check import ServiceCheck
from sqlalchemy import select, func
from app.services import active_diagnostics as probes


@pytest.fixture
def auth(monkeypatch):
    key = "active-probe-fixture-" + "x" * 32
    monkeypatch.setattr(settings, "api_auth_enabled", True)
    monkeypatch.setattr(settings, "api_key", SecretStr(key))
    monkeypatch.setattr(settings, "active_diagnostics_enabled", True)
    monkeypatch.setattr(settings, "network_policy_enabled", True)
    monkeypatch.setattr(settings, "allowed_networks", "192.0.2.0/24")
    return {"X-API-Key": key}


@pytest.fixture
def target():
    with SessionLocal.begin() as db:
        device = Device(ip_address="192.0.2.41")
        other = Device(ip_address="192.0.2.42")
        denied = Device(ip_address="198.51.100.41")
        db.add_all([device, other, denied])
        db.flush()
        tcp = Service(device_id=device.id, name="tcp", protocol="tcp", port=443)
        http = Service(device_id=device.id, name="http", protocol="http",
                       url="http://192.0.2.41/")
        foreign = Service(device_id=other.id, name="foreign", protocol="tcp", port=443)
        disabled = Service(device_id=device.id, name="disabled", protocol="tcp",
                           port=443, enabled=False)
        mismatch = Service(device_id=device.id, name="mismatch", protocol="http",
                           url="http://192.0.2.42/")
        db.add_all([tcp, http, foreign, disabled, mismatch])
        db.flush()
        return device.device_uid, denied.device_uid, tcp.id, http.id, foreign.id, disabled.id, mismatch.id


def path(uid):
    return f"/api/diagnostics/devices/{uid}/probes"


@pytest.fixture(autouse=True)
def prohibit_network(monkeypatch):
    probes._budget.reset()
    def fail(*args, **kwargs):
        pytest.fail("Unexpected network probe")
    for name in ("ping_host", "check_tcp"):
        monkeypatch.setattr(probes, name, fail)


def test_denials(auth, target, monkeypatch):
    client = TestClient(app)
    uid, denied, tcp, http, foreign, disabled, mismatch = target
    assert client.post(path(uid), json={"confirm": True}).status_code == 401
    assert client.post(path(denied), headers=auth, json={"confirm": True}).status_code == 403
    assert client.post(path(uuid4()), headers=auth, json={"confirm": True}).status_code == 404
    for service in (foreign, disabled):
        assert client.post(path(uid), headers=auth, json={"confirm": True, "service_id": service}).status_code == 404
    assert client.post(path(uid), headers=auth, json={"confirm": True, "service_id": mismatch}).status_code == 422
    assert client.post(path(uid), headers=auth, json={"confirm": True, "url": "http://example.org"}).status_code == 422
    monkeypatch.setattr(settings, "active_diagnostics_enabled", False)
    assert client.post(path(uid), headers=auth, json={"confirm": True}).status_code == 403


def test_mocked_probes(auth, target, monkeypatch):
    uid, _, tcp, http, *_ = target
    calls = []
    def ping(ip):
        calls.append(("icmp", ip))
        return {"status": "online", "latency_ms": 1}
    def tcp_check(ip, port, timeout):
        calls.append(("tcp", ip, port))
        assert timeout <= 3
        return {"status": "open", "error": "private"}
    monkeypatch.setattr(probes, "ping_host", ping)
    monkeypatch.setattr(probes, "check_tcp", tcp_check)

    client = TestClient(app)
    for payload, protocol in [({"confirm": True}, "icmp"), ({"confirm": True, "service_id": tcp}, "tcp")]:
        result = client.post(path(uid), headers=auth, json=payload)
        assert result.status_code == 200, result.text
        assert result.json()["protocol"] == protocol
        assert "error" not in result.json()
        assert result.headers["cache-control"] == "no-store"
    assert calls == [("icmp", "192.0.2.41"), ("tcp", "192.0.2.41", 443)]


def test_capacity(auth, target):
    assert probes._slots.acquire(blocking=False)
    assert probes._slots.acquire(blocking=False)
    try:
        assert TestClient(app).post(path(target[0]), headers=auth, json={"confirm": True}).status_code == 429
    finally:
        probes._slots.release()
        probes._slots.release()


def test_confirmation_and_http_disabled(auth, target):
    client = TestClient(app)
    uid, _, _, http, *_ = target
    for payload in ({}, {"confirm": False}):
        assert client.post(path(uid), headers=auth, json=payload).status_code == 422
    response = client.post(path(uid), headers=auth,
                           json={"confirm": True, "service_id": http})
    assert response.status_code == 422
    assert response.json()["detail"] == "http_probe_unavailable"


def test_rate_budget(auth, target):
    client = TestClient(app)
    for _ in range(12):
        assert probes._budget.check("active-probes", 12, 60)[0]
    response = client.post(path(target[0]), headers=auth, json={"confirm": True})
    assert response.status_code == 429
    assert response.json()["detail"] == "probe_rate_exceeded"

def test_probe_does_not_persist_monitoring(auth, target, monkeypatch):
    uid, _, tcp, *_ = target
    monkeypatch.setattr(probes, "ping_host", lambda ip: {"status": "online"})
    monkeypatch.setattr(probes, "check_tcp", lambda *a, **k: {"status": "open"})
    client = TestClient(app)
    for payload in ({"confirm": True}, {"confirm": True, "service_id": tcp}):
        assert client.post(path(uid), headers=auth, json=payload).status_code == 200
    with SessionLocal() as db:
        assert db.scalar(select(func.count()).select_from(HealthCheck)) == 0
        assert db.scalar(select(func.count()).select_from(ServiceCheck)) == 0
        assert db.scalar(select(Device).where(Device.device_uid == uid)).status == "unknown"
        assert db.get(Service, tcp).status == "unknown"

@pytest.mark.parametrize("changed", ["device_ip", "device_uid", "service_port", "service_timeout", "service_enabled"])
def test_changed_target(auth, target, monkeypatch, changed):
    from sqlalchemy.orm import Session

    uid, _, tcp, *_ = target
    original_refresh = Session.refresh

    def changed_refresh(self, instance, *args, **kwargs):
        original_refresh(self, instance, *args, **kwargs)
        if isinstance(instance, Device):
            if changed == "device_ip":
                instance.ip_address = "192.0.2.99"
            elif changed == "device_uid":
                instance.device_uid = uuid4()
        elif isinstance(instance, Service):
            if changed == "service_port":
                instance.port = 8443
            elif changed == "service_timeout":
                instance.timeout_seconds = 2.0
            elif changed == "service_enabled":
                instance.enabled = False

    monkeypatch.setattr(Session, "refresh", changed_refresh)
    monkeypatch.setattr(probes, "check_tcp", lambda *a, **k: {"status": "open"})
    response = TestClient(app).post(path(uid), headers=auth,
                                    json={"confirm": True, "service_id": tcp})
    assert response.status_code == 409, response.text
    assert response.json()["detail"] == "target_changed"
    assert response.headers["cache-control"] == "no-store"
    with SessionLocal() as db:
        device = db.scalar(select(Device).where(Device.device_uid == uid))
        assert device.ip_address == "192.0.2.41"
        service = db.get(Service, tcp)
        assert service.port == 443
        assert service.timeout_seconds == 3.0
        assert service.enabled