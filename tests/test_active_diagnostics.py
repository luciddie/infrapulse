from uuid import uuid4

import pytest
from fastapi.testclient import TestClient
from pydantic import SecretStr

from app.config import settings
from app.database import SessionLocal
from app.main import app
from app.models.device import Device
from app.models.service import Service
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
    def fail(*args, **kwargs):
        pytest.fail("Unexpected network probe")
    for name in ("ping_host", "check_tcp", "check_http"):
        monkeypatch.setattr(probes, name, fail)


def test_denials(auth, target, monkeypatch):
    client = TestClient(app)
    uid, denied, tcp, http, foreign, disabled, mismatch = target
    assert client.post(path(uid), json={}).status_code == 401
    assert client.post(path(denied), headers=auth, json={}).status_code == 403
    assert client.post(path(uuid4()), headers=auth, json={}).status_code == 404
    for service in (foreign, disabled):
        assert client.post(path(uid), headers=auth, json={"service_id": service}).status_code == 404
    assert client.post(path(uid), headers=auth, json={"service_id": mismatch}).status_code == 403
    assert client.post(path(uid), headers=auth, json={"url": "http://example.org"}).status_code == 422
    monkeypatch.setattr(settings, "active_diagnostics_enabled", False)
    assert client.post(path(uid), headers=auth, json={}).status_code == 403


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
    def http_check(url, expected_status, timeout):
        calls.append(("http", url))
        assert timeout <= 3
        return {"status": "healthy", "status_code": 200}
    monkeypatch.setattr(probes, "ping_host", ping)
    monkeypatch.setattr(probes, "check_tcp", tcp_check)
    monkeypatch.setattr(probes, "check_http", http_check)
    client = TestClient(app)
    for payload, protocol in [({}, "icmp"), ({"service_id": tcp}, "tcp"),
                              ({"service_id": http}, "http")]:
        result = client.post(path(uid), headers=auth, json=payload)
        assert result.status_code == 200, result.text
        assert result.json()["protocol"] == protocol
        assert "error" not in result.json()
        assert result.headers["cache-control"] == "no-store"
    assert calls == [("icmp", "192.0.2.41"), ("tcp", "192.0.2.41", 443),
                     ("http", "http://192.0.2.41/")]


def test_capacity(auth, target):
    assert probes._slots.acquire(blocking=False)
    assert probes._slots.acquire(blocking=False)
    try:
        assert TestClient(app).post(path(target[0]), headers=auth, json={}).status_code == 429
    finally:
        probes._slots.release()
        probes._slots.release()
