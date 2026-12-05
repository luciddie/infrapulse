"""Destructive executor tests against the guarded disposable test database only."""
from datetime import datetime, timedelta, timezone
import json

import pytest
from pydantic import SecretStr
from sqlalchemy import select, func, text, event
from sqlalchemy.exc import SQLAlchemyError

from app.config import settings
from app.database import SessionLocal, engine
from app.models.device import Device
from app.models.health_check import HealthCheck
from app.models.incident import Incident
from app.models.retention import RetentionRun
from app.services import retention_policy, retention_engine


@pytest.fixture
def apply_fixture(monkeypatch):
    assert settings.db_name == "infrapulse_test"
    with engine.connect() as conn:
        assert conn.scalar(text("SELECT current_database()")) == "infrapulse_test"
    # Test-only allowlist; production configuration remains blocked.
    monkeypatch.setattr(retention_policy, "SUPPORTED_APPLY", frozenset({"health_checks"}))
    monkeypatch.setattr(retention_engine, "SUPPORTED_APPLY", frozenset({"health_checks"}))
    monkeypatch.setattr(settings, "api_auth_enabled", True)
    monkeypatch.setattr(settings, "retention_policy_json", SecretStr(json.dumps({
        "enabled": True, "mode": "apply", "confirm_irreversible_deletion": True,
        "batch_size": 5, "datasets": [{"dataset": "health_checks",
            "retention_days": 30, "keep_latest": 100}]
    })))
    now = datetime.now(timezone.utc)
    with SessionLocal.begin() as db:
        device = Device(ip_address="192.0.2.31")
        db.add(device)
        db.flush()
        uid = device.id
        db.add_all([HealthCheck(device_id=uid, status="online",
                    checked_at=now-timedelta(days=40, minutes=i)) for i in range(110)])
    return uid


def counts():
    with SessionLocal.begin() as db:
        return (db.scalar(select(func.count()).select_from(HealthCheck)),
                db.scalar(select(func.count()).select_from(RetentionRun)))


def test_apply_batch_and_floor(apply_fixture):
    for expected in (105, 100):
        result = retention_engine._apply_one("health_checks")
        assert result.outcome == "success"
        assert result.deleted_count == 5
        assert counts()[0] == expected
    assert retention_engine._apply_one("health_checks").deleted_count == 0
    assert counts() == (100, 3)
    with SessionLocal.begin() as db:
        assert db.scalar(select(func.sum(RetentionRun.deleted_count))) == 10


def test_apply_rechecks_incident_after_preview(apply_fixture):
    assert retention_engine.preview("health_checks").candidate_count == 5
    with SessionLocal.begin() as db:
        db.add(Incident(device_id=apply_fixture, status="open", reason="fixture"))
    result = retention_engine._apply_one("health_checks")
    assert result.outcome == "success" and result.deleted_count == 0
    assert counts() == (110, 1)


def test_apply_audit_failure_rolls_back(apply_fixture):
    def fail_audit(conn, cursor, statement, parameters, context, executemany):
        if statement.lstrip().upper().startswith("INSERT INTO RETENTION_RUNS"):
            raise SQLAlchemyError("synthetic audit failure")
    event.listen(engine, "before_cursor_execute", fail_audit)
    try:
        result = retention_engine._apply_one("health_checks")
    finally:
        event.remove(engine, "before_cursor_execute", fail_audit)
    assert result.outcome == "error"
    assert result.deleted_count == 0
    assert counts() == (110, 0)


def test_apply_writer_contention(apply_fixture):
    with SessionLocal.begin() as writer:
        writer.execute(text("LOCK TABLE health_checks IN ROW EXCLUSIVE MODE"))
        result = retention_engine._apply_one("health_checks")
        assert result.outcome == "error"
    assert counts() == (110, 0)


def test_apply_concurrent_retention_lock(apply_fixture):
    with SessionLocal.begin() as other:
        other.execute(text("SELECT pg_advisory_xact_lock(1229997650, 173)"))
        result = retention_engine._apply_one("health_checks")
        assert result.outcome == "error" and result.error_code == "lock_conflict"
    assert counts() == (110, 0)


def test_apply_capacity(apply_fixture, monkeypatch):
    monkeypatch.setattr(retention_engine, "MAX_RUNS", 0)
    result = retention_engine._apply_one("health_checks")
    assert result.outcome == "error" and result.error_code == "capacity"
    assert counts() == (110, 0)


def test_apply_lost_dispatch(apply_fixture):
    probes = iter((True, False))
    result = retention_engine._apply_one("health_checks", can_dispatch=lambda: next(probes))
    assert result.outcome == "error" and result.error_code == "interrupted"
    assert counts() == (110, 0)
