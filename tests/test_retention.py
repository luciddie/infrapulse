from datetime import datetime, timedelta, timezone
import json

import pytest
from fastapi.testclient import TestClient
from pydantic import SecretStr
from sqlalchemy import select, func

from app.config import settings
from app.database import SessionLocal
from app.main import app
from app.models.device import Device
from app.models.health_check import HealthCheck
from app.models.incident import Incident
from app.models.retention import RetentionRun
from app.services.retention_policy import load_retention_policy, DatasetPolicy, DEFAULTS
from app.services.retention_engine import candidate_statement, preview, _apply_one, RetentionError


@pytest.fixture
def configured(monkeypatch):
    monkeypatch.setattr(settings, "api_auth_enabled", True)
    monkeypatch.setattr(settings, "api_key", SecretStr("fixture-retention-key-" + "x"*32))
    raw = json.dumps({"enabled": True, "batch_size": 5, "datasets": [
        {"dataset": name, "retention_days": days, "keep_latest": keep}
        for name, (days, keep) in DEFAULTS.items()]})
    monkeypatch.setattr(settings, "retention_policy_json", SecretStr(raw))
    return load_retention_policy(raw, api_auth_enabled=True)


@pytest.mark.parametrize("raw", [
    '{"enabled":true}',
    '{"enabled":false,"enabled":true}',
    '{"enabled":"true"}',
    '{"batch_size":501}',
    '{"mode":"apply","enabled":true,"confirm_irreversible_deletion":true,"datasets":[{"dataset":"configuration_archives","retention_days":90,"keep_latest":10}]}',
    '{"datasets":[{"dataset":"health_checks","retention_days":29,"keep_latest":100}]}',
    '{"datasets":[{"dataset":"health_checks","retention_days":30,"keep_latest":99}]}',
])
def test_invalid_policy(raw):
    with pytest.raises(ValueError, match="Invalid retention policy"):
        load_retention_policy(raw, api_auth_enabled=True)


def test_policy_requires_auth(configured):
    with pytest.raises(ValueError):
        load_retention_policy(configured.model_dump_json(), api_auth_enabled=False)


def test_all_candidate_queries_execute(configured):
    now = datetime.now(timezone.utc)
    with SessionLocal.begin() as db:
        for item in configured.datasets:
            assert db.execute(candidate_statement(item, now=now, batch_size=5)).all() == []


def test_preview_preserves_latest_and_open_incident(configured):
    now = datetime.now(timezone.utc)
    with SessionLocal.begin() as db:
        device = Device(ip_address="192.0.2.21")
        db.add(device)
        db.flush()
        uid = device.id
        db.add_all([HealthCheck(device_id=uid, status="online",
                    checked_at=now-timedelta(days=40, minutes=i)) for i in range(110)])
    result = preview("health_checks")
    assert result.outcome == "success"
    assert result.candidate_count == 5 and result.batch_limit_reached
    assert result.deleted_count == 0
    with SessionLocal.begin() as db:
        assert db.scalar(select(func.count()).select_from(HealthCheck)) == 110
        assert db.scalar(select(func.count()).select_from(RetentionRun)) == 0
        db.add(Incident(device_id=uid, status="open", reason="fixture", started_at=now))
    assert preview("health_checks").candidate_count == 0


def test_cutoff_and_latest_floor(configured):
    now = datetime.now(timezone.utc)
    item = DatasetPolicy(dataset="health_checks", retention_days=30, keep_latest=100)
    with SessionLocal.begin() as db:
        d = Device(ip_address="192.0.2.22")
        db.add(d)
        db.flush()
        old = HealthCheck(device_id=d.id, status="online", checked_at=now-timedelta(days=31))
        exact = HealthCheck(device_id=d.id, status="online", checked_at=item.cutoff(now))
        db.add_all([old, exact]+[HealthCheck(device_id=d.id, status="online",
                    checked_at=now-timedelta(minutes=i)) for i in range(100)])
        db.flush()
        assert [r[0] for r in db.execute(candidate_statement(item, now=now, batch_size=5))] == [old.id]


def test_apply_is_blocked(configured):
    with pytest.raises(RetentionError, match="unsupported"):
        _apply_one("health_checks")


def test_storage_api(configured, monkeypatch):
    client = TestClient(app)
    headers = {"X-API-Key": settings.api_key.get_secret_value()}
    for path in ("summary","policy","status","runs","preview/health_checks"):
        assert client.get("/api/storage/"+path).status_code == 401
        result = client.get("/api/storage/"+path, headers=headers)
        assert result.status_code == 200, result.text
        assert result.headers["cache-control"] == "no-store"
    assert client.get("/api/storage/summary", headers=headers).json()["missing_relations"] == []
    assert client.get("/api/storage/preview/health_checks", headers=headers).json()["deleted_count"] == 0
    assert client.post("/api/storage/preview/health_checks", headers=headers).status_code == 405
    assert client.get("/api/storage/runs?limit=101", headers=headers).status_code == 422
    monkeypatch.setattr(settings, "retention_policy_json", SecretStr('{"enabled":false}'))
    assert client.get("/api/storage/preview/health_checks", headers=headers).status_code == 409
    monkeypatch.setattr(settings, "api_auth_enabled", False)
    assert client.get("/api/storage/summary").status_code == 403
