"""Security regressions; no external network probes."""
import pytest
from fastapi.testclient import TestClient
from pydantic import SecretStr, ValidationError
from unittest.mock import Mock, MagicMock
from uuid import uuid4

from app.config import Settings, settings
from app.main import app
from app.security import NetworkPolicyError, enforce_network_policy

client = TestClient(app)
TEST_KEY = "fictional-test-key-" + "x" * 32


@pytest.fixture
def secured(monkeypatch):
    monkeypatch.setattr(settings, "api_auth_enabled", True)
    monkeypatch.setattr(settings, "api_key", SecretStr(TEST_KEY))
    monkeypatch.setattr(settings, "network_policy_enabled", True)
    monkeypatch.setattr(settings, "allowed_networks", "192.0.2.0/24,127.0.0.1/32")


@pytest.mark.parametrize("headers", [{}, {"X-API-Key": "wrong"}])
def test_auth_denied(secured, headers, caplog):
    response = client.get("/api/devices", headers=headers)
    assert response.status_code == 401
    assert TEST_KEY not in response.text
    assert TEST_KEY not in caplog.text
    assert "event=api_auth_denied" in caplog.text


def test_auth_valid_and_probes(secured, monkeypatch):
    monkeypatch.setattr("app.main.check_database", lambda: True)
    assert client.get("/api/devices", headers={"X-API-Key": TEST_KEY}).status_code == 200
    assert client.get("/health").status_code == 200
    assert client.get("/ready").status_code == 200
    assert client.get("/metrics").status_code == 200


def test_auth_disabled(monkeypatch):
    monkeypatch.setattr(settings, "api_auth_enabled", False)
    assert client.get("/api/devices").status_code == 200


@pytest.mark.parametrize("target", ["192.0.2.15", "192.0.2.0/24", "127.0.0.1"])
def test_allowed_network(secured, target):
    enforce_network_policy(target)


@pytest.mark.parametrize("target", ["198.51.100.1", "192.0.2.0/23", "::1", "invalid"])
def test_denied_network(secured, target):
    with pytest.raises(NetworkPolicyError):
        enforce_network_policy(target)


def test_scan_denied_before_execution(secured, monkeypatch):
    start = Mock()
    monkeypatch.setattr("app.api.network.scan_manager.start_scan", start)
    response = client.post("/api/scan", json={"network": "198.51.100.0/24"},
                           headers={"X-API-Key": TEST_KEY})
    assert response.status_code == 403
    start.assert_not_called()


def test_scan_manager_denied_before_database(secured, monkeypatch):
    from app.services.scan_manager import ScanManager
    db = Mock()
    monkeypatch.setattr("app.services.scan_manager.SessionLocal", db)
    manager = ScanManager()
    try:
        with pytest.raises(NetworkPolicyError):
            manager.start_scan(cidr="198.51.100.0/24")
        db.begin.assert_not_called()
    finally:
        manager.executor.shutdown()


def test_icmp_denied_before_probe(secured, monkeypatch):
    from app.services import health_checker
    session = MagicMock()
    session.__enter__.return_value.get.return_value.ip_address = "198.51.100.1"
    monkeypatch.setattr(health_checker, "SessionLocal", lambda: session)
    probe = Mock()
    monkeypatch.setattr(health_checker, "ping_host", probe)
    with pytest.raises(NetworkPolicyError):
        health_checker.check_device(1)
    probe.assert_not_called()


@pytest.mark.parametrize("protocol", ["tcp", "http"])
def test_service_denied_before_probe(secured, monkeypatch, protocol):
    from types import SimpleNamespace
    from app.services import service_checker
    session = MagicMock()
    session.__enter__.return_value.get.side_effect = [
        SimpleNamespace(enabled=True, device_id=1, protocol=protocol, port=80,
                        url="http://198.51.100.1", timeout_seconds=1, expected_status=200),
        SimpleNamespace(id=1, device_uid=uuid4(), ip_address="198.51.100.1"),
    ]
    monkeypatch.setattr(service_checker, "SessionLocal", lambda: session)
    tcp, http = Mock(), Mock()
    monkeypatch.setattr(service_checker, "check_tcp", tcp)
    monkeypatch.setattr(service_checker, "check_http", http)
    with pytest.raises(NetworkPolicyError):
        service_checker.check_service(1)
    tcp.assert_not_called()
    http.assert_not_called()


@pytest.mark.parametrize("overrides", [
    {"api_auth_enabled": True, "api_key": None},
    {"api_auth_enabled": True, "api_key": "short"},
    {"network_policy_enabled": True, "allowed_networks": ""},
    {"allowed_networks": "not-a-network"},
    {"monitoring_workers": 0},
    {"monitoring_interval": 0},
    {"db_port": 65536},
    {"environment": "production", "api_auth_enabled": False},
    {"rate_limit_requests": 0},
    {"rate_limit_window_seconds": 0},
])
def test_invalid_settings(overrides):
    defaults = dict(postgres_password="fictional-password", api_auth_enabled=False,
                    api_key=None, network_policy_enabled=False, allowed_networks="")
    defaults.update(overrides)
    with pytest.raises(ValidationError) as exc:
        Settings(_env_file=None, **defaults)
    assert "fictional-password" not in str(exc.value)

def test_direct_scanner_denied(secured, monkeypatch):
    from app.services import scanner
    probe = Mock()
    monkeypatch.setattr(scanner, "ping_host", probe)
    with pytest.raises(NetworkPolicyError):
        scanner.scan_network("198.51.100.0/24")
    probe.assert_not_called()


def test_scanner_cli_forwards_options(monkeypatch, capsys):
    import sys
    from app.services import scanner
    scan = Mock(return_value=[])
    monkeypatch.setattr(scanner, "scan_network", scan)
    monkeypatch.setattr(sys, "argv", ["scanner", "192.0.2.0/24",
                                      "--workers", "3", "--allow-large-scan"])
    scanner.main()
    scan.assert_called_once_with("192.0.2.0/24", interface_ip=None,
                                 resolve_dns=False, workers=3, allow_large_scan=True)


def test_new_management_endpoints_require_key(secured):
    for method, path, payload in (
        ("GET", "/api/devices/summary", None),
        ("GET", "/api/devices/export", None),
        ("GET", "/api/devices/1/audit", None),
        ("PATCH", "/api/devices/1", {"notes": "test"}),
        ("GET", "/api/network-profiles", None),
        ("POST", "/api/network-profiles", {"name": "Lab", "network": "192.0.2.0/24"}),
        ("GET", "/api/monitoring/config", None),
    ):
        assert client.request(method, path, json=payload).status_code == 401


def test_production_settings_require_auth():
    cfg = Settings(
        _env_file=None,
        environment="production",
        postgres_password="fictional-password",
        api_auth_enabled=True,
        api_key=TEST_KEY,
    )
    assert cfg.environment == "production"
    assert cfg.api_auth_enabled is True


def test_rate_limiting_blocks_excess_api_requests_but_allows_probes(monkeypatch):
    from app.security import rate_limiter

    rate_limiter.reset()
    monkeypatch.setattr(settings, "api_auth_enabled", False)
    monkeypatch.setattr(settings, "rate_limit_enabled", True)
    monkeypatch.setattr(settings, "rate_limit_requests", 2)
    monkeypatch.setattr(settings, "rate_limit_window_seconds", 60)
    monkeypatch.setattr("app.main.check_database", lambda: True)

    assert client.get("/api/devices").status_code == 200
    assert client.get("/api/devices").status_code == 200
    blocked = client.get("/api/devices")
    assert blocked.status_code == 429
    assert int(blocked.headers["Retry-After"]) >= 1
    assert client.get("/health").status_code == 200
    assert client.get("/ready").status_code == 200
    rate_limiter.reset()
