import pytest
from fastapi.testclient import TestClient

from app.main import app


client = TestClient(app)


def test_root():
    response = client.get("/")

    assert response.status_code == 200
    assert response.json()["name"] == "InfraPulse"


def test_health():
    response = client.get("/health")

    assert response.status_code == 200
    assert response.json()["status"] == "healthy"


def test_ready_success(monkeypatch):
    from app import main as app_main

    monkeypatch.setattr(app_main, "check_database", lambda: True)
    response = client.get("/ready")

    assert response.status_code == 200
    assert response.json() == {"status": "ready", "database": "connected"}


def test_ready_failure_and_sanitization(monkeypatch):
    from app import main as app_main

    monkeypatch.setattr(
        app_main,
        "check_database",
        lambda: (_ for _ in ()).throw(
            RuntimeError("postgresql://infrapulse:secret_pw@postgres:5432/infrapulse")
        ),
    )
    response = client.get("/ready")

    assert response.status_code == 503
    assert response.json() == {"detail": "Database is not ready"}
    assert "secret_pw" not in response.text
    assert "postgresql://" not in response.text

    monkeypatch.setattr(app_main, "check_database", lambda: False)
    response_false = client.get("/ready")
    assert response_false.status_code == 503
    assert response_false.json() == {"detail": "Database is not ready"}


def test_ready_sets_statement_timeout_and_sanitizes_hostname():
    from app import database as app_db

    # Verify check_database executes SET LOCAL statement_timeout = 3000 against infrapulse_test
    assert app_db.check_database() is True

    # Verify /ready never leaks hostname or traceback on OperationalError
    from sqlalchemy.exc import OperationalError
    from app import main as app_main

    def raise_op_error():
        raise OperationalError(
            "SELECT 1",
            {},
            Exception("could not translate host name \"postgres-internal.prod\" to address"),
        )

    with pytest.MonkeyPatch.context() as mp:
        mp.setattr(app_main, "check_database", raise_op_error)
        resp = client.get("/ready")

    assert resp.status_code == 503
    assert resp.json() == {"detail": "Database is not ready"}
    assert "postgres-internal" not in resp.text
    assert "Traceback" not in resp.text


def test_invalid_network():
    response = client.post(
        "/api/scan",
        json={"network": "invalid"}
    )

    assert response.status_code == 400


def test_invalid_interface():
    response = client.post(
        "/api/scan",
        json={
            "network": "127.0.0.1/32",
            "interface_ip": "string"
        }
    )

    assert response.status_code == 422


def test_invalid_workers():
    response = client.post(
        "/api/scan",
        json={
            "network": "127.0.0.1/32",
            "workers": 100
        }
    )

    assert response.status_code == 422

def test_large_scan_rejected():
    response = client.post(
        "/api/scan",
        json={"network": "10.0.0.0/20"}
    )

    assert response.status_code == 400


def test_scan_not_found():
    response = client.get("/api/scans/unknown")

    assert response.status_code == 404


def test_results_not_found():
    response = client.get(
        "/api/scans/unknown/results"
    )

    assert response.status_code == 404
def test_successful_scan(monkeypatch):
    import time
    from app.services import scan_manager

    def fake_scan(**kwargs):
        return [
            {
                "ip": "127.0.0.1",
                "status": "online",
                "latency_ms": 1.0,
                "latency_upper_bound_ms": None,
                "mac": None,
                "vendor": None,
                "hostname": None
            }
        ]

    monkeypatch.setattr(
        scan_manager,
        "scan_network",
        fake_scan
    )

    response = client.post(
        "/api/scan",
        json={"network": "127.0.0.1/32"}
    )

    assert response.status_code == 202

    scan_id = response.json()["scan_id"]

    for _ in range(100):
        response = client.get(
            f"/api/scans/{scan_id}"
        )

        status = response.json()["status"]

        if status in ("completed", "failed"):
            break

        time.sleep(0.02)

    assert status == "completed"

    response = client.get(
        f"/api/scans/{scan_id}/results"
    )

    assert response.status_code == 200

    data = response.json()

    assert data["scanned_hosts"] == 1
    assert data["online_devices"] == 1
    assert data["devices"][0]["ip"] == "127.0.0.1"

def test_inventory_server_query_sort_and_pagination():
    from app.database import SessionLocal
    from app.repositories.devices import upsert_device
    with SessionLocal.begin() as db:
        for i in range(1, 551):
            # Two valid documentation subnets, with deterministic numerical ordering.
            ip = f"192.0.2.{i}" if i <= 254 else (
                f"198.51.100.{i-254}" if i <= 508 else f"203.0.113.{i-508}"
            )
            device = upsert_device(db, {"ip": ip, "hostname": f"router-{i}", "vendor": "Lab%Vendor" if i == 550 else "Lab Router"})
            if i % 2 == 0:
                device.status = "offline"
    response = client.get("/api/devices", params={"limit": 24, "offset": 528, "sort": "ip"})
    assert response.status_code == 200
    data = response.json()
    assert data["total"] == 550
    assert len(data["devices"]) == 22
    assert data["devices"][-1]["hostname"] == "router-550"
    response = client.get("/api/devices", params={"q": "ROUTER", "status": "offline", "sort": "ip", "direction": "desc", "limit": 2})
    assert response.status_code == 200
    assert response.json()["total"] == 275
    assert [r["hostname"] for r in response.json()["devices"]] == ["router-550", "router-548"]
    response = client.get("/api/devices", params={"q": "%"})
    assert response.json()["total"] == 1
    assert response.json()["devices"][0]["hostname"] == "router-550"
    response = client.get("/api/devices", params={"q": "_"})
    assert response.json()["total"] == 0
    response = client.get("/api/devices", params={"sort": "ip", "limit": 12})
    assert [r["ip_address"] for r in response.json()["devices"]] == [f"192.0.2.{i}" for i in range(1, 13)]
    for params in ({"sort": "invalid"}, {"direction": "invalid"}, {"status": "invalid"}, {"q": "x"*256}):
        assert client.get("/api/devices", params=params).status_code == 422


def test_device_metadata_patch_and_discovery_preservation():
    from app.database import SessionLocal
    from app.repositories.devices import upsert_device
    with SessionLocal.begin() as db:
        device = upsert_device(db, {"ip": "192.0.2.45", "hostname": "auto-router"})
        device_id = device.id
    url = f"/api/devices/{device_id}"
    assert client.get(url).json()["display_name"] is None
    response = client.patch(url, json={
        "display_name": " Core Router ", "category": "Router",
        "location": "Server room", "floor": "1", "zone": "Lab",
        "asset_tag": "IT-0001", "notes": "Operator notes",
    })
    assert response.status_code == 200
    assert response.json()["display_name"] == "Core Router"
    assert response.json()["hostname"] == "auto-router"
    assert client.get("/api/devices", params={"q": "IT-0001"}).json()["total"] == 1
    assert client.get("/api/devices", params={"q": "Server room"}).json()["total"] == 1
    with SessionLocal.begin() as db:
        upsert_device(db, {"ip": "192.0.2.45", "hostname": "new-auto-host"})
    record = client.get(url).json()
    assert record["hostname"] == "new-auto-host"
    assert record["display_name"] == "Core Router"
    assert record["notes"] == "Operator notes"
    assert client.patch(url, json={"notes": None}).json()["notes"] is None
    assert client.patch(url, json={"zone": "  "}).json()["zone"] is None
    assert client.get(url).json()["asset_tag"] == "IT-0001"
    for payload in ({"ip_address": "192.0.2.99"}, {"status": "offline"},
                    {"notes": "x"*4001}, {"display_name": 5},
                    {"location": "a\x00b"}):
        assert client.patch(url, json=payload).status_code == 422
    assert client.patch("/api/devices/999999", json={"notes": "test"}).status_code == 404
    assert client.get(url).json()["ip_address"] == "192.0.2.45"


def test_device_metadata_audit_records_only_actual_changes():
    from app.database import SessionLocal
    from app.repositories.devices import upsert_device
    with SessionLocal.begin() as db:
        device_id = upsert_device(db, {"ip": "192.0.2.80"}).id
    url = f"/api/devices/{device_id}"
    assert client.get(url + "/audit").json()["total"] == 0
    assert client.patch(url, json={"location": "Lab A"}).status_code == 200
    assert client.patch(url, json={"location": "Lab A"}).status_code == 200
    assert client.patch(url, json={"location": "Lab B", "notes": "Moved"}).status_code == 200
    assert client.patch(url, json={"status": "offline"}).status_code == 422
    with SessionLocal.begin() as db:
        upsert_device(db, {"ip": "192.0.2.80", "hostname": "scanner-update"})
    data = client.get(url + "/audit", params={"limit": 1}).json()
    assert data["total"] == 2
    assert len(data["entries"]) == 1
    assert data["entries"][0]["changes"] == {
        "location": {"before": "Lab A", "after": "Lab B"},
        "notes": {"before": None, "after": "Moved"},
    }
    older = client.get(url + "/audit", params={"offset": 1}).json()
    assert older["entries"][0]["changes"] == {
        "location": {"before": None, "after": "Lab A"}
    }
    assert client.get("/api/devices/999999/audit").status_code == 404
    assert client.get(url + "/audit", params={"limit": 101}).status_code == 422


def test_network_profiles_crud_and_no_probe(monkeypatch):
    from unittest.mock import Mock
    from app.config import settings
    probe = Mock()
    monkeypatch.setattr("app.api.network.scan_manager.start_scan", probe)
    monkeypatch.setattr(settings, "network_policy_enabled", True)
    monkeypatch.setattr(settings, "allowed_networks", "192.0.2.0/24")
    url = "/api/network-profiles"
    payload = {"name": "Lab", "network": "192.0.2.0/28", "workers": 4,
               "interface_ip": "192.0.2.1", "resolve_dns": True}
    response = client.post(url, json=payload)
    assert response.status_code == 201
    profile_id = response.json()["id"]
    assert client.get(url).json()["total"] == 1
    assert client.post(url, json=payload).status_code == 409
    assert client.post(url, json={**payload, "network": "198.51.100.0/24"}).status_code == 403
    for changes in ({"network": "192.0.2.1/24"}, {"network": "0.0.0.0/0"},
                    {"workers": 17}, {"allow_large_scan": True}, {"name": " "}):
        assert client.post(url, json={**payload, **changes}).status_code == 422
    assert client.put(f"{url}/{profile_id}", json={**payload, "name": "Updated"}).json()["name"] == "Updated"
    assert client.delete(f"{url}/{profile_id}").status_code == 204
    assert client.get(url).json()["total"] == 0
    assert client.delete(f"{url}/{profile_id}").status_code == 404
    probe.assert_not_called()


def test_inventory_export_and_summary():
    import csv
    import io
    from app.database import SessionLocal
    from app.repositories.devices import upsert_device
    with SessionLocal.begin() as db:
        device = upsert_device(db, {"ip": "192.0.2.90", "hostname": "=1+1"})
        device.location = "Test room"
        device.notes = "line 1\nline 2"
        device.vendor = "MikroTik"
        device.category = "Router"
        device.site = "Lab Site"
        other = upsert_device(db, {"ip": "192.0.2.91"})
        other.status = "offline"
    assert client.get("/api/devices/summary").json() == {
        "total": 2, "online": 1, "offline": 1, "unknown": 0}
    response = client.get("/api/devices/export", params={"format": "json", "status": "online"})
    assert response.status_code == 200
    assert response.json()["total"] == 1
    assert response.json()["devices"][0]["hostname"] == "=1+1"
    assert response.json()["devices"][0]["location"] == "Test room"
    assert "attachment" in response.headers["content-disposition"]
    response = client.get("/api/devices/export", params={"format": "csv", "q": "Test room"})
    rows = list(csv.DictReader(io.StringIO(response.content.decode("utf-8-sig"))))
    assert len(rows) == 1
    assert rows[0]["hostname"] == "'=1+1"
    assert rows[0]["notes"] == "line 1\nline 2"
    for key, value in (("vendor", "MikroTik"), ("category", "Router"), ("site", "Lab Site")):
        filtered = client.get("/api/devices/export", params={"format": "json", key: value})
        assert filtered.status_code == 200
        assert filtered.json()["total"] == 1
        assert filtered.json()["devices"][0]["ip_address"] == "192.0.2.90"
    assert client.get("/api/devices/export", params={"format": "xml"}).status_code == 422


def test_monitoring_config_reports_safe_effective_settings(monkeypatch):
    from app.config import settings
    monkeypatch.setattr(settings, "monitoring_enabled", False)
    monkeypatch.setattr(settings, "monitoring_interval", 90)
    monkeypatch.setattr(settings, "monitoring_workers", 3)
    response = client.get("/api/monitoring/config")
    assert response.status_code == 200
    data = response.json()
    assert data["enabled"] is False
    assert data["interval_seconds"] == 90
    assert data["workers"] == 3
    assert data["configuration_source"] == "environment"
    assert "api_key" not in data and "telegram_bot_token" not in data
