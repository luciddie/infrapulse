from datetime import datetime, timedelta, timezone
from types import SimpleNamespace

import pytest
from fastapi.testclient import TestClient
from pydantic import SecretStr
from sqlalchemy import select
from sqlalchemy.exc import IntegrityError

from app.config import settings
from app.database import SessionLocal
from app.main import app
from app.models.interface_sample import InterfaceSample
from app.repositories.devices import upsert_device
from app.repositories.topology import upsert_interface
from app.repositories.interface_samples import record_interface_sample
from app.services.snmp.counters import normalize_counters as snmp_counters
from app.services.routeros.counters import normalize_counters as router_counters
from app.services.routeros.client import RouterOsFailure

client = TestClient(app)


@pytest.fixture
def port():
    now = datetime.now(timezone.utc) - timedelta(seconds=30)
    with SessionLocal.begin() as db:
        device = upsert_device(db, {"ip": "192.0.2.10"})
        interface = upsert_interface(db, device_id=device.id, collector="snmp",
            interface_key="1", name="ether1", observed_at=now,
            admin_status="up", oper_status="up", speed_bps=1_000_000_000)
        return interface.id, now


def write(db, port, seconds, status="up", **changes):
    interface_id, now = port
    fields = dict(interface_name="ether1", admin_status="up", oper_status=status,
        speed_bps=1_000_000_000, rx_bytes=2**63 + seconds*12500000,
        tx_bytes=2**63 + seconds*6250000, uptime_ticks=100000+seconds*100,
        counter_discontinuity=0)
    fields.update(changes)
    record_interface_sample(db, interface_id=interface_id,
        collected_at=now+timedelta(seconds=seconds), **fields)


def test_history_precision_and_boundary(port, monkeypatch):
    monkeypatch.setattr(settings, "api_auth_enabled", False)
    with SessionLocal.begin() as db:
        write(db, port, 0)
        write(db, port, 10)
        write(db, port, 10, rx_bytes=1)
    response = client.get(f"/api/interfaces/{port[0]}/history?limit=1")
    assert response.status_code == 200
    data = response.json()
    assert data["total"] == 2
    assert data["samples"][0]["rx_bytes"] == str(2**63 + 125000000)
    assert data["samples"][0]["rates"]["rx_bps"] == 100000000
    assert data["samples"][0]["rates"]["rx_errors_per_second"] is None
    older = client.get(f"/api/interfaces/{port[0]}/history?limit=1&offset=1").json()
    assert older["samples"][0]["rates"]["quality"] == "no_baseline"


def test_events_and_empty_history(port, monkeypatch):
    monkeypatch.setattr(settings, "api_auth_enabled", False)
    base = f"/api/interfaces/{port[0]}"
    assert client.get(base+"/history").json()["samples"] == []
    with SessionLocal.begin() as db:
        write(db, port, 0)
        write(db, port, 10, "down")
        write(db, port, 20)
    response = client.get(base+"/port-events")
    assert response.status_code == 200
    result = response.json()
    assert result["transition_count"] == 2
    assert [row["event_type"] for row in result["events"]] == ["link_up", "link_down"]
    assert client.get(base+"/history?limit=201").status_code == 422
    assert client.get(base+"/port-events?window_seconds=86401").status_code == 422
    assert client.get("/api/interfaces/999999/history").status_code == 404


def test_history_auth(port, monkeypatch):
    monkeypatch.setattr(settings, "api_auth_enabled", True)
    key = "test-port-key-only-123456789012345"
    monkeypatch.setattr(settings, "api_key", SecretStr(key))
    for suffix in ("history", "port-events"):
        path = f"/api/interfaces/{port[0]}/{suffix}"
        assert client.get(path).status_code == 401
        assert client.get(path, headers={"X-API-Key": key}).status_code == 200


def test_counter_constraints(port):
    with SessionLocal() as db:
        with pytest.raises(IntegrityError):
            write(db, port, 0, rx_bytes=2**64)
        db.rollback()
        assert db.scalars(select(InterfaceSample)).all() == []


def test_counter_normalization():
    snmp = snmp_counters(1, {"ifHCInOctets": {1: 2**64-1}, "ifHCOutOctets": {1: -1},
                             "ifInErrors": {1: 2**32}, "ifOutErrors": {1: 0}})
    assert snmp.rx_bytes == 2**64-1 and snmp.tx_bytes is None
    assert snmp.rx_errors is None and snmp.tx_errors == 0
    interface = SimpleNamespace(interface_key="*1", name="ether1")
    rows = [{".id": "*1", "name": "ether1", "rx-byte": str(2**64-1), "tx-byte": "invalid"}]
    router = router_counters(rows, [interface])[0]
    assert router.rx_bytes == 2**64-1 and router.tx_bytes is None
    with pytest.raises(RouterOsFailure):
        router_counters(rows+rows, [interface])
    with pytest.raises(RouterOsFailure):
        router_counters([], [interface])
