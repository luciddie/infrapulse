from contextlib import contextmanager
from threading import Event

from app.services.collection_leadership import collection_leadership
from app.services.collection_lifecycle import CollectionScheduler


def test_postgres_leadership_exclusive_and_released():
    with collection_leadership() as first:
        assert first is not None and first()
        with collection_leadership() as second:
            assert second is None
        assert first()
    with collection_leadership() as third:
        assert third is not None and third()


def test_disabled_scheduler_no_database():
    @contextmanager
    def forbidden():
        raise AssertionError("Disabled scheduler contacted database")
        yield
    scheduler = CollectionScheduler(leadership=forbidden)
    scheduler.start('{"enabled":false}', environ={})
    assert scheduler.thread is None
    scheduler.stop()


def test_shutdown_releases_leadership(monkeypatch):
    from app.services import collection_lifecycle as lifecycle

    entered, exited = Event(), Event()

    class FakeEngine:
        enabled = True

        def __init__(self, *args, **kwargs):
            self.stop_event = Event()

        def run_due(self, *, can_dispatch):
            assert can_dispatch()
            entered.set()
            return 0

        def status(self):
            return []

        def seconds_until_due(self):
            return 300

    @contextmanager
    def leadership():
        try:
            yield lambda: True
        finally:
            exited.set()

    monkeypatch.setattr(lifecycle.settings, "api_auth_enabled", True)
    monkeypatch.setattr(lifecycle.settings, "network_policy_enabled", True)
    monkeypatch.setattr(lifecycle, "CollectionEngine", FakeEngine)
    scheduler = CollectionScheduler(leadership=leadership)
    scheduler.start('{"enabled":false}', environ={})
    try:
        assert entered.wait(5)
    finally:
        scheduler.stop()
    assert exited.is_set()
    assert scheduler.thread is None


def test_collection_status_api(monkeypatch):
    from fastapi.testclient import TestClient
    from pydantic import SecretStr
    from app.config import settings
    from app.main import app
    from app.services.collection_lifecycle import collection_scheduler

    monkeypatch.setattr(settings, "api_auth_enabled", True)
    key = "test-collection-status-key-1234567890"
    monkeypatch.setattr(settings, "api_key", SecretStr(key))
    client = TestClient(app)
    collection_scheduler.start('{"enabled":false}', environ={})
    try:
        assert client.get("/api/collection/status").status_code == 401
        result = client.get("/api/collection/status", headers={"X-API-Key": key})
        assert result.status_code == 200
        assert result.json() == {"enabled": False, "running": False,
                                 "leader_last_observed": False,
                                 "scope": "local_process", "targets": []}
    finally:
        collection_scheduler.stop()


def test_collection_metrics_bounded_labels():
    import pytest
    from prometheus_client import REGISTRY
    from app.metrics import record_collection_attempt

    name = "infrapulse_collection_attempts_total"
    labels = {"collector": "snmp", "outcome": "success"}
    before = REGISTRY.get_sample_value(name, labels) or 0
    record_collection_attempt("snmp", "success", 1.5)
    assert REGISTRY.get_sample_value(name, labels) == before + 1
    assert REGISTRY.get_sample_value("infrapulse_collection_last_success_timestamp_seconds",
                                     {"collector": "snmp"}) > 0
    with pytest.raises(ValueError):
        record_collection_attempt("192.0.2.10", "success", 1.0)
    with pytest.raises(ValueError):
        record_collection_attempt("snmp", "arbitrary-error-text", 1.0)


def test_enabled_requires_security_controls(monkeypatch):
    import json
    import pytest
    from app.services import collection_lifecycle as lifecycle

    class FakeEngine:
        enabled = True

        def __init__(self, *args, **kwargs):
            pass

    raw = json.dumps({"enabled": True, "targets": [{
        "device_uid": "12345678-1234-4234-8234-123456789abc",
        "expected_ip": "192.0.2.10",
        "collector": "snmp",
        "secret_ref": "INFRAPULSE_COLLECTION_SECRET_LAB",
    }]})
    monkeypatch.setattr(lifecycle, "CollectionEngine", FakeEngine)
    monkeypatch.setattr(lifecycle.settings, "api_auth_enabled", False)
    monkeypatch.setattr(lifecycle.settings, "network_policy_enabled", False)
    scheduler = CollectionScheduler()
    with pytest.raises(ValueError, match="API authentication"):
        scheduler.start(raw)
    monkeypatch.setattr(lifecycle.settings, "api_auth_enabled", True)
    with pytest.raises(ValueError, match="network policy"):
        scheduler.start(raw)
    assert scheduler.thread is None
