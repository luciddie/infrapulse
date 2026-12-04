from datetime import datetime, timedelta, timezone
from uuid import uuid4

import pytest
from fastapi.testclient import TestClient
from pydantic import SecretStr
from sqlalchemy import select, func
from sqlalchemy.exc import IntegrityError

from app.config import settings
from app.database import SessionLocal
from app.main import app
from app.models.topology import NetworkInterface, NeighborObservation, CollectionRun
from app.repositories.devices import upsert_device
from app.repositories.topology import (
    lock_target, upsert_interface, upsert_neighbor, record_collection,
)

client = TestClient(app)


@pytest.fixture
def target():
    with SessionLocal.begin() as db:
        device = upsert_device(db, {"ip": "192.0.2.10"})
        return device.id, device.device_uid, device.ip_address


@pytest.fixture
def now():
    return datetime.now(timezone.utc)


def interface(db, device_id, at, status="up", key="1"):
    return upsert_interface(
        db, device_id=device_id, collector="snmp", interface_key=key,
        name="ether" + key, observed_at=at, admin_status="up",
        oper_status=status, speed_bps=1_000_000_000,
    )


def neighbor(db, interface_id, at, expires, remote_id=None):
    return upsert_neighbor(
        db, local_interface_id=interface_id, protocol="lldp",
        remote_chassis_id="mac:00:11:22:33:44:55", remote_port_id="ether2",
        observed_at=at, expires_at=expires, remote_device_id=remote_id,
    )


def test_interface_deduplication_and_order(target, now):
    with SessionLocal.begin() as db:
        first = interface(db, target[0], now)
        row_id = first.id
        assert interface(db, target[0], now).id == row_id
        latest = interface(db, target[0], now + timedelta(seconds=2), "down")
        assert latest.id == row_id
        stale = interface(db, target[0], now + timedelta(seconds=1))
        assert stale.oper_status == "down"
        assert stale.first_seen == now
        assert stale.last_seen == now + timedelta(seconds=2)
        assert db.scalar(select(func.count(NetworkInterface.id))) == 1


def test_neighbor_deduplication_and_expiry(target, now):
    with SessionLocal.begin() as db:
        port = interface(db, target[0], now)
        first = neighbor(db, port.id, now, now + timedelta(seconds=60))
        row_id = first.id
        latest = neighbor(db, port.id, now + timedelta(seconds=5), now + timedelta(seconds=120))
        assert latest.id == row_id
        stale = neighbor(db, port.id, now, now + timedelta(seconds=60))
        assert stale.expires_at == now + timedelta(seconds=120)
        assert db.scalar(select(func.count(NeighborObservation.id))) == 1
        with pytest.raises(ValueError):
            neighbor(db, port.id, now, now - timedelta(seconds=1))


def test_target_revalidation(target):
    with SessionLocal.begin() as db:
        assert lock_target(db, *target).id == target[0]
        with pytest.raises(ValueError):
            lock_target(db, target[0], uuid4(), target[2])
        with pytest.raises(ValueError):
            lock_target(db, target[0], target[1], "192.0.2.99")


def test_collection_validation_and_rollback(target, now):
    with SessionLocal() as db:
        interface(db, target[0], now)
        record_collection(db, device_id=target[0], collector="snmp",
                          started_at=now, finished_at=now, outcome="error", error_code="timeout")
        with pytest.raises(ValueError):
            record_collection(db, device_id=target[0], collector="snmp",
                              started_at=now, finished_at=now, outcome="success", error_code="timeout")
        db.rollback()
        assert db.scalar(select(func.count(CollectionRun.id))) == 0
        assert db.scalar(select(func.count(NetworkInterface.id))) == 0


def test_foreign_key_integrity(now):
    with SessionLocal() as db:
        with pytest.raises(IntegrityError):
            interface(db, 999999, now)
        db.rollback()


def test_topology_api(target, now, monkeypatch):
    monkeypatch.setattr(settings, "api_auth_enabled", False)
    with SessionLocal.begin() as db:
        remote = upsert_device(db, {"ip": "192.0.2.20"})
        remote_id = remote.id
        port = interface(db, target[0], now)
        old = interface(db, target[0], now - timedelta(minutes=5), key="2")
        neighbor(db, port.id, now, now + timedelta(hours=1), remote_id)
        neighbor(db, old.id, now - timedelta(minutes=5), now - timedelta(minutes=1))
        record_collection(db, device_id=target[0], collector="snmp",
                          started_at=now, finished_at=now, outcome="success")
    base = f"/api/devices/{target[0]}"
    response = client.get(base + "/interfaces?limit=1")
    assert response.status_code == 200
    assert response.json()["total"] == 2
    assert len(response.json()["interfaces"]) == 1
    assert client.get(base + "/interfaces?limit=201").status_code == 422
    assert client.get(base + "/neighbors").json()["total"] == 2
    assert client.get(base + "/collection-runs").json()["runs"][0]["outcome"] == "success"
    graph = client.get("/api/topology").json()
    assert graph["total"] == 2
    assert {node["id"] for node in graph["nodes"]} == {target[0], remote_id}
    assert sorted(row["stale"] for row in graph["observations"]) == [False, True]
    active = client.get("/api/topology?include_stale=false").json()
    assert active["total"] == 1
    assert active["observations"][0]["remote_device_id"] == remote_id
    assert active["observations"][0]["resolved"] is True
    assert client.get("/api/topology?limit=1&offset=1").json()["total"] == 2
    assert client.get("/api/devices/999999/interfaces").status_code == 404


def test_topology_api_auth(target, monkeypatch):
    monkeypatch.setattr(settings, "api_auth_enabled", True)
    key = "test-topology-key-only-123456789012345"
    monkeypatch.setattr(settings, "api_key", SecretStr(key))
    for path in ("/api/topology", *(f"/api/devices/{target[0]}/{suffix}" for suffix in
                                   ("interfaces", "neighbors", "collection-runs"))):
        assert client.get(path).status_code == 401
        assert client.get(path, headers={"X-API-Key": key}).status_code == 200
