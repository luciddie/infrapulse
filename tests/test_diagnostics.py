from datetime import datetime, timedelta, timezone
from types import SimpleNamespace
from uuid import uuid4

import pytest
from fastapi.testclient import TestClient
from pydantic import SecretStr
from sqlalchemy import select, func
from sqlalchemy.exc import SQLAlchemyError

from app.config import settings
from app.database import SessionLocal
from app.main import app
from app.models.device import Device
from app.models.health_check import HealthCheck
from app.models.service import Service
from app.models.service_check import ServiceCheck
from app.models.incident import Incident
from app.models.service_incident import ServiceIncident
from app.models.topology import NetworkInterface, NeighborObservation, CollectionRun
from app.repositories.diagnostic_evidence import collect_passive
from app.services.diagnostic_evidence import observation, classify_freshness


@pytest.fixture
def auth(monkeypatch):
    key = "diagnostics-fixture-" + "x"*32
    monkeypatch.setattr(settings, "api_auth_enabled", True)
    monkeypatch.setattr(settings, "api_key", SecretStr(key))
    return {"X-API-Key": key}


@pytest.mark.parametrize("age,expected", [(-1,"future"),(0,"fresh"),
    (300,"fresh"),(301,"stale")])
def test_freshness_boundary(age, expected):
    now = datetime.now(timezone.utc)
    assert classify_freshness(now-timedelta(seconds=age), now) == expected


@pytest.mark.parametrize("source,status,age,state", [
    ("health_checks","online",10,"success"),
    ("health_checks","no_response",10,"failure"),
    ("health_checks","online",301,"unknown"),
    ("health_checks","no_response",-1,"unknown"),
    ("health_checks","unexpected",10,"unknown"),
    ("service_checks","healthy",10,"success"),
    ("service_checks","timeout",10,"failure"),
])
def test_observation_normalization(source,status,age,state):
    now = datetime.now(timezone.utc)
    row = SimpleNamespace(id=1,status=status,checked_at=now-timedelta(seconds=age),
        latency_ms=float("nan"),latency_upper_bound_ms=-1)
    result = observation(source,row,now)
    assert result.state == state
    assert result.latency_ms is None and result.latency_upper_bound_ms is None
    assert result.identity_verified is False


def test_api_auth_and_missing_device(auth, monkeypatch):
    client = TestClient(app)
    path = "/api/diagnostics/devices/"+str(uuid4())
    assert client.get(path).status_code == 401
    assert client.get(path,headers={"X-API-Key":"wrong"}).status_code == 401
    assert client.get(path,headers=auth).status_code == 404
    assert client.get("/api/diagnostics/devices/not-a-uuid",headers=auth).status_code == 422
    assert client.post(path,headers=auth).status_code == 405
    monkeypatch.setattr(settings,"api_auth_enabled",False)
    assert client.get(path).status_code == 403


def test_database_failure_sanitized(auth, monkeypatch):
    def fail(_):
        raise SQLAlchemyError("synthetic private database detail")
    monkeypatch.setattr("app.api.diagnostics.collect_passive",fail)
    response = TestClient(app).get("/api/diagnostics/devices/"+str(uuid4()),headers=auth)
    assert response.status_code == 503
    assert response.json() == {"detail":"diagnostic_evidence_unavailable"}
    assert response.headers["cache-control"] == "no-store"


def test_empty_inventory_evidence(auth):
    with SessionLocal.begin() as db:
        device = Device(ip_address="192.0.2.41")
        db.add(device)
        db.flush()
        uid = device.device_uid
    response = TestClient(app).get("/api/diagnostics/devices/"+str(uid),headers=auth)
    assert response.status_code == 200,response.text
    data = response.json()
    assert response.headers["cache-control"] == "no-store"
    assert data["network_io"] is False
    assert data["health"]["freshness"] == "missing"
    assert data["health"]["state"] == "unknown"
    assert data["services"] == []
    assert data["incidents"]["device"] == []
    assert data["topology"]["interfaces"] == []


def test_passive_snapshot_isolation_and_limits(auth):
    now = datetime.now(timezone.utc)
    stamp = now-timedelta(seconds=10)
    with SessionLocal.begin() as db:
        a,b = Device(ip_address="192.0.2.42"),Device(ip_address="192.0.2.43")
        db.add_all([a,b])
        db.flush()
        uid,other_uid = a.device_uid,b.device_uid
        db.add_all([
            HealthCheck(device_id=a.id,status="online",checked_at=stamp-timedelta(minutes=10)),
            HealthCheck(device_id=a.id,status="no_response",checked_at=stamp),
            HealthCheck(device_id=b.id,status="online",checked_at=now),
            Incident(device_id=a.id,status="open",reason="private reason",started_at=stamp),
            Incident(device_id=b.id,status="open",reason="other reason",started_at=stamp),
        ])
        for i in range(34):
            service = Service(device_id=a.id,name=f"service-{i}",protocol="tcp",port=443,
                enabled=i!=0)
            db.add(service)
            db.flush()
            db.add(ServiceCheck(service_id=service.id,status="open",checked_at=stamp,error="private detail"))
            db.add(ServiceIncident(service_id=service.id,status="open",reason="private reason",started_at=stamp))
        interface = NetworkInterface(device_id=a.id,collector="snmp",interface_key="1",
            name="fixture",admin_status="up",oper_status="down",first_seen=stamp,last_seen=stamp)
        db.add(interface)
        db.flush()
        db.add(NeighborObservation(local_interface_id=interface.id,protocol="lldp",
            remote_chassis_id="fixture",remote_port_id="1",remote_device_id=b.id,
            first_seen=stamp,last_seen=stamp,expires_at=now-timedelta(seconds=1)))
        db.add_all([CollectionRun(device_id=a.id,collector=collector,started_at=stamp,
            finished_at=stamp,outcome=outcome) for collector,outcome in
            [("snmp","success"),("routeros","partial")]])
    result = collect_passive(uid)
    assert result.device_uid == uid
    assert result.health.state == "failure"
    assert len(result.services) == 32 and result.services_truncated
    assert all(s.enabled for s in result.services)
    assert len(result.incidents.device) == 1
    assert len(result.incidents.services) == 32 and result.incidents.services_truncated
    assert result.topology.interfaces[0].oper_status == "down"
    assert result.topology.neighbors[0].remote_device_uid == other_uid
    assert result.topology.neighbors[0].expired
    assert result.topology.forwarding_verified is False
    assert {c.collector for c in result.topology.collections} == {"snmp","routeros"}
    assert "private" not in result.model_dump_json()
    assert collect_passive(other_uid).health.state == "success"
    assert collect_passive(other_uid).services == []
    with SessionLocal.begin() as db:
        assert db.scalar(select(func.count()).select_from(HealthCheck)) == 3
        assert db.scalar(select(func.count()).select_from(ServiceCheck)) == 34


def test_port_incidents_are_scoped_and_bounded(auth):
    from app.models.port_alert import PortAlertRuleRecord, PortIncident
    now = datetime.now(timezone.utc)-timedelta(seconds=10)
    with SessionLocal.begin() as db:
        a,b = Device(ip_address="192.0.2.44"),Device(ip_address="192.0.2.45")
        db.add_all([a,b])
        db.flush()
        uid,other_uid = a.device_uid,b.device_uid
        for i in range(34):
            rule = PortAlertRuleRecord(device_uid=uid if i<33 else other_uid,
                collector="snmp",interface_key=str(i+1),expected_name="fixture",
                kind="link_down",enabled=True,consecutive=2)
            db.add(rule)
            db.flush()
            db.add(PortIncident(rule_id=rule.id,status="open",reason="link_down",started_at=now))
        rule = PortAlertRuleRecord(device_uid=uid,collector="snmp",
            interface_key="99",expected_name="resolved",kind="link_down",consecutive=2)
        db.add(rule)
        db.flush()
        db.add(PortIncident(rule_id=rule.id,status="resolved",reason="link_down",
            started_at=now-timedelta(hours=1),resolved_at=now,recovery_reason="link_up"))
        resolved_rule_id = rule.id
    result = collect_passive(uid)
    assert len(result.incidents.ports) == 32
    assert result.incidents.ports_truncated
    assert all(p.source=="port_incidents" and p.timestamp_valid and
               not p.current_impact_verified for p in result.incidents.ports)
    assert resolved_rule_id not in {p.subject_id for p in result.incidents.ports}
    other = collect_passive(other_uid)
    assert len(other.incidents.ports)==1 and not other.incidents.ports_truncated
    assert other.incidents.ports[0].incident_id not in {p.incident_id for p in result.incidents.ports}


def test_repeatable_read_during_concurrent_update(auth, monkeypatch):
    from sqlalchemy import event
    from app.database import engine
    now = datetime.now(timezone.utc)-timedelta(seconds=10)
    with SessionLocal.begin() as db:
        device = Device(ip_address="192.0.2.46")
        db.add(device)
        db.flush()
        uid,device_id = device.device_uid,device.id
        db.add(HealthCheck(device_id=device_id,status="online",checked_at=now))
    changed = False
    def after_select(conn,cursor,statement,parameters,context,executemany):
        nonlocal changed
        # The inventory SELECT has already established the read snapshot.
        if not changed and "FROM devices" in statement and "devices.device_uid" in statement and statement.lstrip().upper().startswith("SELECT"):
            changed = True
            with SessionLocal.begin() as writer:
                d = writer.get(Device,device_id)
                d.ip_address="192.0.2.47"
                writer.add(HealthCheck(device_id=device_id,status="no_response",
                    checked_at=now+timedelta(seconds=1)))
    event.listen(engine,"after_cursor_execute",after_select)
    try:
        result = collect_passive(uid)
    finally:
        event.remove(engine,"after_cursor_execute",after_select)
    assert changed
    assert result.current_ip=="192.0.2.46"
    assert result.health.state=="success"
    latest=collect_passive(uid)
    assert latest.current_ip=="192.0.2.47"
    assert latest.health.state=="failure"
