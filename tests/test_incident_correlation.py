from datetime import datetime, timedelta, timezone
from uuid import uuid4

import pytest
from fastapi.testclient import TestClient
from pydantic import SecretStr
from sqlalchemy.exc import SQLAlchemyError

from app.config import settings
from app.main import app
from app.services.diagnostic_evidence import PassiveDiagnostics
from app.services.incident_correlation import correlate


NOW = datetime(2026, 12, 5, tzinfo=timezone.utc)


def observation(source, state, age=0, ident=1, freshness="fresh"):
    return dict(source=source, state=state, observation_id=ident,
                observed_at=NOW-timedelta(seconds=age), freshness=freshness)


def snapshot(health="failure", service="success", age=0, enabled=True,
             freshness="fresh", **overrides):
    data = dict(device_uid=uuid4(), current_ip="192.0.2.41", observed_at=NOW,
                health=observation("health_checks", health),
                services=[dict(service_id=1, protocol="tcp", enabled=enabled,
                    observation=observation("service_checks", service, age, 2, freshness))],
                services_truncated=False,
                incidents=dict(device=[], services=[], ports=[], device_truncated=False,
                               services_truncated=False, ports_truncated=False),
                topology=dict(interfaces=[], neighbors=[], collections=[],
                              interfaces_truncated=False, neighbors_truncated=False))
    data.update(overrides)
    return PassiveDiagnostics.model_validate(data)


@pytest.mark.parametrize("health,service,code", [
    ("failure", "success", "icmp_filtering_possible"),
    ("success", "failure", "service_issue_possible"),
    ("failure", "failure", None),
    ("success", "success", None),
])
def test_health_service_rules(health, service, code):
    result = correlate(snapshot(health, service))
    assert [h.code for h in result.hypotheses] == ([code] if code else [])
    for hypothesis in result.hypotheses:
        assert not hypothesis.root_cause_confirmed
        assert hypothesis.alternatives and hypothesis.limitations
        assert [e.observation_id for e in hypothesis.evidence] == [1, 2]
    assert not result.network_io


@pytest.mark.parametrize("age,enabled,freshness,count", [
    (60, True, "fresh", 1), (61, True, "fresh", 0),
    (0, False, "fresh", 0), (301, True, "stale", 0),
    (-1, True, "future", 0),
])
def test_comparability(age, enabled, freshness, count):
    assert len(correlate(snapshot(age=age, enabled=enabled,
                                 freshness=freshness)).hypotheses) == count


def test_missing_and_truncation():
    data = snapshot(health="unknown", services=[], services_truncated=True)
    result = correlate(data)
    assert not result.hypotheses
    assert result.truncated
    assert set(result.missing_evidence) == {
        "fresh_icmp_observation", "fresh_enabled_service_observation",
        "fresh_interface_observation"}


def test_interface_rule():
    data = snapshot(health="unknown").model_dump()
    data["topology"]["interfaces"] = [
        dict(interface_id=i, collector="snmp", admin_status=admin,
             oper_status="down", observed_at=NOW, freshness=fresh)
        for i, admin, fresh in [(1, "up", "fresh"), (2, "down", "fresh"),
                                (3, "up", "stale")]]
    result = correlate(PassiveDiagnostics.model_validate(data))
    assert [h.code for h in result.hypotheses] == ["interface_issue_possible"]
    assert result.hypotheses[0].evidence[0].observation_id == 1


@pytest.mark.parametrize("age,delta,valid,count", [
    (240, 60, True, 1), (239, 61, True, 0),
    (301, 0, True, 0), (0, 0, False, 0), (-1, 0, True, 0),
])
def test_incident_pairs(age, delta, valid, count):
    data = snapshot(health="unknown").model_dump()
    for group, source, stamp, ident in [
        ("device", "incidents", age, 1),
        ("services", "service_incidents", age+delta, 2)]:
        data["incidents"][group] = [dict(source=source, incident_id=ident,
            subject_id=1, started_at=NOW-timedelta(seconds=stamp),
            timestamp_valid=valid)]
    result = correlate(PassiveDiagnostics.model_validate(data))
    assert len(result.hypotheses) == count
    if count:
        assert result.hypotheses[0].code == "concurrent_incidents_possible"
        assert not result.hypotheses[0].root_cause_confirmed


def test_hypothesis_limit_and_order():
    data = snapshot().model_dump()
    data["services"] = [dict(service_id=i, protocol="tcp", enabled=True,
        observation=observation("service_checks", "success", ident=i))
        for i in range(32, 0, -1)]
    parsed = PassiveDiagnostics.model_validate(data)
    result = correlate(parsed)
    assert result.truncated and len(result.hypotheses) == 16
    assert [h.evidence[1].observation_id for h in result.hypotheses] == list(range(1, 17))
    assert result == correlate(parsed)


def test_api_auth_and_errors(monkeypatch):
    key = "correlation-fixture-" + "x"*32
    monkeypatch.setattr(settings, "api_auth_enabled", True)
    monkeypatch.setattr(settings, "api_key", SecretStr(key))
    headers = {"X-API-Key": key}
    data = snapshot()
    path = f"/api/diagnostics/devices/{data.device_uid}/correlation"
    client = TestClient(app)
    assert client.get(path).status_code == 401
    assert client.get(path, headers={"X-API-Key": "wrong"}).status_code == 401
    monkeypatch.setattr("app.api.diagnostics.collect_passive", lambda uid: None)
    assert client.get(path, headers=headers).status_code == 404
    monkeypatch.setattr("app.api.diagnostics.collect_passive", lambda uid: data)
    response = client.get(path, headers=headers)
    assert response.status_code == 200
    assert response.json() == correlate(data).model_dump(mode="json")
    assert response.headers["cache-control"] == "no-store"
    def fail(uid):
        raise SQLAlchemyError("private database detail")
    monkeypatch.setattr("app.api.diagnostics.collect_passive", fail)
    response = client.get(path, headers=headers)
    assert response.status_code == 503
    assert response.json() == {"detail": "diagnostic_evidence_unavailable"}
    monkeypatch.setattr(settings, "api_auth_enabled", False)
    assert client.get(path).status_code == 403
