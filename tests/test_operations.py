"""Operations overview integration tests (disposable PostgreSQL only)."""
from datetime import datetime, timedelta, timezone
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
from app.models.service import Service
from app.models.incident import Incident
from app.models.service_incident import ServiceIncident
from app.models.diagnostic_run import DiagnosticRun

PATH = "/api/operations/overview"


@pytest.fixture
def auth(monkeypatch):
    key = "operations-fixture-" + "x" * 32
    monkeypatch.setattr(settings, "api_auth_enabled", True)
    monkeypatch.setattr(settings, "api_key", SecretStr(key))
    return {"X-API-Key": key}


def test_empty_overview(auth):
    response = TestClient(app).get(PATH, headers=auth)
    assert response.status_code == 200, response.text
    data = response.json()
    assert response.headers["cache-control"] == "no-store"
    assert data["devices"] == dict(total=0, online=0, offline=0, unknown=0)
    assert data["services"] == dict(total=0, enabled=0, disabled=0,
                                    recorded_healthy=0, recorded_failed=0, unknown=0)
    assert data["open_incidents"] == dict(device=0, service=0, port=0)
    assert data["recent_snapshots"] == []
    assert data["recent_snapshots_truncated"] is False


def test_overview_aggregates_and_limits_metadata(auth):
    now = datetime.now(timezone.utc) - timedelta(minutes=1)
    with SessionLocal.begin() as db:
        devices = [Device(ip_address=f"192.0.2.{i}", status=status)
                   for i, status in enumerate(("online", "offline", "unknown"), 1)]
        db.add_all(devices)
        db.flush()
        services = [Service(device_id=devices[0].id, name=f"fixture-{i}",
                            protocol="tcp", port=8000+i, enabled=enabled, status=status)
                    for i, (enabled, status) in enumerate(
                        [(True, "open"), (True, "healthy"), (True, "closed"),
                         (True, "unhealthy"), (True, "unreachable"), (True, "timeout"),
                         (True, "unknown"), (False, "open")])]
        db.add_all(services)
        db.flush()
        db.add(Incident(device_id=devices[1].id, status="open", reason="fixture"))
        db.add(ServiceIncident(service_id=services[2].id, status="open", reason="fixture"))
        db.add(Incident(device_id=devices[0].id, status="resolved", reason="fixture",
                        started_at=now, resolved_at=now))
        for i in range(22):
            created = now + timedelta(seconds=i)
            db.add(DiagnosticRun(run_uid=uuid4(), device_uid=devices[0].device_uid,
                                 kind="passive", created_at=created, observed_at=created,
                                 schema_version=1, result={"private_payload": "not returned"}))
    response = TestClient(app).get(PATH, headers=auth)
    assert response.status_code == 200, response.text
    data = response.json()
    assert data["devices"] == dict(total=3, online=1, offline=1, unknown=1)
    assert data["services"] == dict(total=8, enabled=7, disabled=1,
                                    recorded_healthy=2, recorded_failed=4, unknown=1)
    assert data["open_incidents"] == dict(device=1, service=1, port=0)
    assert len(data["recent_snapshots"]) == 20
    assert data["recent_snapshots_truncated"] is True
    dates = [datetime.fromisoformat(x["created_at"]) for x in data["recent_snapshots"]]
    assert dates == sorted(dates, reverse=True)
    assert "private_payload" not in response.text
    with SessionLocal() as db:
        assert db.scalar(select(func.count()).select_from(DiagnosticRun)) == 22


def test_authentication_and_read_only_method(auth, monkeypatch):
    client = TestClient(app)
    assert client.get(PATH).status_code == 401
    assert client.get(PATH, headers={"X-API-Key": "wrong"}).status_code == 401
    assert client.post(PATH, headers=auth).status_code == 405
    monkeypatch.setattr(settings, "api_auth_enabled", False)
    assert client.get(PATH).status_code == 403


def test_database_failure_is_sanitized(auth, monkeypatch):
    def fail():
        raise SQLAlchemyError("private connection details")
    monkeypatch.setattr("app.api.operations.collect_overview", fail)
    response = TestClient(app).get(PATH, headers=auth)
    assert response.status_code == 503
    assert response.json() == {"detail": "operations_overview_unavailable"}
    assert response.headers["cache-control"] == "no-store"
    assert "private connection details" not in response.text
