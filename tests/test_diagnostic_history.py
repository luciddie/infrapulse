"""Diagnostic history regression tests; disposable database only."""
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
from app.models.diagnostic_run import DiagnosticRun
from app.repositories.diagnostic_history import list_history, save_result
from app.repositories.retention_diagnostics import diagnostic_candidates
from app.services.active_diagnostics import ProbeResult, ProbeRejected
from app.services.retention_policy import DatasetPolicy, RetentionPolicy


@pytest.fixture
def auth(monkeypatch):
    key = "history-fixture-" + "x" * 32
    monkeypatch.setattr(settings, "api_auth_enabled", True)
    monkeypatch.setattr(settings, "api_key", SecretStr(key))
    return {"X-API-Key": key}


@pytest.fixture
def device_uid():
    with SessionLocal.begin() as db:
        device = Device(ip_address="192.0.2.41")
        db.add(device)
        db.flush()
        return device.device_uid


def path(uid):
    return f"/api/diagnostics/devices/{uid}/history"


def count():
    with SessionLocal() as db:
        return db.scalar(select(func.count()).select_from(DiagnosticRun))


def test_explicit_save_and_read(auth, device_uid):
    client = TestClient(app)
    assert client.get(path(device_uid).removesuffix("/history"), headers=auth).status_code == 200
    assert count() == 0
    for kind in ("passive", "correlation"):
        response = client.post(path(device_uid), headers=auth, json={"kind": kind})
        assert response.status_code == 201, response.text
        row = response.json()
        assert row["kind"] == kind and row["schema_version"] == 1
        assert row["device_uid"] == str(device_uid)
        assert row["result"]["device_uid"] == str(device_uid)
        assert response.headers["cache-control"] == "no-store"
        assert client.get(path(device_uid) + "/" + row["run_uid"], headers=auth).json() == row
    assert count() == 2


def test_active_save_and_rejection(auth, device_uid, monkeypatch):
    def probe(uid, request):
        assert request.confirm is True
        return ProbeResult(device_uid=uid, ip_address="192.0.2.41",
                           service_id=None, protocol="icmp", status="online",
                           observed_at=datetime.now(timezone.utc))
    monkeypatch.setattr("app.api.diagnostics.run_probe", probe)
    client = TestClient(app)
    payload = {"kind": "active", "probe": {"confirm": True}}
    response = client.post(path(device_uid), headers=auth, json=payload)
    assert response.status_code == 201, response.text
    assert response.json()["kind"] == "active"
    def reject(*args):
        raise ProbeRejected(403, "active_diagnostics_disabled")
    monkeypatch.setattr("app.api.diagnostics.run_probe", reject)
    assert client.post(path(device_uid), headers=auth, json=payload).status_code == 403
    assert count() == 1


@pytest.mark.parametrize("payload", [
    {"kind": "active"}, {"kind": "active", "probe": {"confirm": False}},
    {"kind": "passive", "probe": {"confirm": True}},
    {"kind": "passive", "result": {"forged": True}}, {"kind": "invalid"},
])
def test_invalid_payload(auth, device_uid, payload):
    assert TestClient(app).post(path(device_uid), headers=auth, json=payload).status_code == 422
    assert count() == 0


def test_auth_and_isolation(auth, device_uid, monkeypatch):
    client = TestClient(app)
    url = path(device_uid)
    assert client.get(url).status_code == 401
    assert client.post(url, json={"kind": "passive"}).status_code == 401
    assert client.get(url, headers={"X-API-Key": "wrong"}).status_code == 401
    row = client.post(url, headers=auth, json={"kind": "passive"}).json()
    other = path(uuid4())
    assert client.get(other, headers=auth).json()["entries"] == []
    assert client.get(other + "/" + row["run_uid"], headers=auth).status_code == 404
    assert client.get(other, headers=auth, params={"before": row["run_uid"]}).status_code == 422
    assert client.post(other, headers=auth, json={"kind": "passive"}).status_code == 404
    monkeypatch.setattr(settings, "api_auth_enabled", False)
    assert client.get(url, headers=auth).status_code == 403


def test_pagination_and_filters(auth, device_uid):
    client = TestClient(app)
    url = path(device_uid)
    for kind in ("passive", "correlation", "passive"):
        assert client.post(url, headers=auth, json={"kind": kind}).status_code == 201
    first = client.get(url, headers=auth, params={"limit": 1}).json()
    assert first["has_more"] and len(first["entries"]) == 1
    second = client.get(url, headers=auth, params={
        "before": first["entries"][0]["run_uid"], "limit": 2}).json()
    assert not second["has_more"] and len(second["entries"]) == 2
    assert len({r["run_uid"] for r in first["entries"] + second["entries"]}) == 3
    assert len(client.get(url, headers=auth, params={"kind": "passive"}).json()["entries"]) == 2
    assert client.get(url, headers=auth, params={"limit": 101}).status_code == 422
    assert client.get(url, headers=auth, params={"since": "2026-01-01T00:00:00"}).status_code == 422
    assert client.get(url, headers=auth, params={
        "since": "2026-01-02T00:00:00Z", "until": "2026-01-01T00:00:00Z"}).status_code == 422


def test_database_failure_sanitized(auth, device_uid, monkeypatch):
    def fail(*args, **kwargs):
        raise SQLAlchemyError("private storage detail")
    monkeypatch.setattr("app.api.diagnostics.list_history", fail)
    response = TestClient(app).get(path(device_uid), headers=auth)
    assert response.status_code == 503
    assert response.json() == {"detail": "diagnostic_history_unavailable"}
    assert response.headers["cache-control"] == "no-store"


def test_retention_preview_floor(device_uid):
    now = datetime.now(timezone.utc)
    with SessionLocal.begin() as db:
        for kind, days in [("passive", 45), ("passive", 40), ("passive", 1),
                           ("correlation", 45), ("active", 30)]:
            stamp = now - timedelta(days=days)
            db.add(DiagnosticRun(run_uid=uuid4(), device_uid=device_uid,
                                 kind=kind, created_at=stamp, observed_at=stamp,
                                 schema_version=1, result={}))
    policy = DatasetPolicy(dataset="diagnostic_runs", retention_days=30, keep_latest=2)
    with SessionLocal.begin() as db:
        rows = db.execute(diagnostic_candidates(policy, now=now, batch_size=10)).all()
        assert len(rows) == 1
        assert db.get(DiagnosticRun, rows[0][0]).created_at == now-timedelta(days=45)
    assert count() == 5
    with pytest.raises(ValueError):
        RetentionPolicy(enabled=True, mode="apply", confirm_irreversible_deletion=True,
                        datasets=(policy,))
