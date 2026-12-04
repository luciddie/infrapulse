import json
from types import SimpleNamespace
from threading import Event, Thread

import pytest

from app.config import settings
from app.database import SessionLocal
from app.models.device import Device
from app.repositories.devices import upsert_device
from app.services.collection_profiles import load_profiles
from app.services.collection_scheduler import CollectionEngine, dispatch, TargetChanged
from app.services.snmp import service as snmp
from app.services.routeros import service as routeros


REF = "INFRAPULSE_COLLECTION_SECRET_LAB"


def config(uid, *, enabled=True, collectors=("snmp",)):
    return load_profiles(json.dumps({"enabled": enabled, "targets": [
        {"device_uid": str(uid), "expected_ip": "192.0.2.10", "collector": name,
         "secret_ref": REF if name == "snmp" else REF + "_ROS",
         "interval_seconds": 60 if name == "snmp" else 120}
        for name in collectors]}))


@pytest.fixture
def env(monkeypatch):
    monkeypatch.setattr(settings, "network_policy_enabled", False)
    return {
        REF: json.dumps(dict(enabled=True, allowed_networks=["192.0.2.0/24"],
                             username="fixture", auth_key="fixture-auth", priv_key="fixture-priv")),
        REF+"_ROS": json.dumps(dict(enabled=True, allowed_networks=["192.0.2.0/24"],
                                    username="fixture", password="fixture-secret")),
    }


@pytest.fixture
def device():
    with SessionLocal.begin() as db:
        row = upsert_device(db, {"ip": "192.0.2.10"})
        return row.id, row.device_uid


def test_independent_intervals(device, env):
    now = [0]
    calls = []
    def run(profile, cfg):
        calls.append(profile.collector)
        return "success"
    engine = CollectionEngine(config(device[1], collectors=("snmp", "routeros")),
                              environ=env, clock=lambda: now[0], runner=run)
    assert engine.run_due() == 2
    assert engine.run_due() == 0
    now[0] = 60
    assert engine.run_due() == 1
    assert calls == ["snmp", "routeros", "snmp"]
    assert engine.seconds_until_due() == 60
    assert engine.status()[0]["last_success"] is not None
    assert "fixture-auth" not in repr(engine.status())
    assert REF not in repr(engine.status())


def test_disabled_and_denied_dispatch(device, env):
    engine = CollectionEngine(config(device[1], enabled=False), environ={},
                              runner=lambda *args: pytest.fail("unexpected dispatch"))
    assert engine.run_due() == 0
    assert engine.status() == []
    engine = CollectionEngine(config(device[1]), environ=env,
                              runner=lambda *args: pytest.fail("unexpected dispatch"))
    assert engine.run_due(can_dispatch=lambda: False) == 0


def test_no_overlapping_cycles(device, env):
    entered, release = Event(), Event()
    def run(*args):
        entered.set()
        assert release.wait(5)
        return "success"
    engine = CollectionEngine(config(device[1], collectors=("snmp", "routeros")),
                              environ=env, runner=run)
    worker = Thread(target=engine.run_due)
    worker.start()
    try:
        assert entered.wait(5)
        assert engine.run_due() == 0
        engine.stop_event.set()
    finally:
        release.set()
        worker.join(5)
    assert not worker.is_alive()
    assert engine.status()[1]["last_outcome"] == "pending"


def test_dispatch_rejects_changed_inventory(device, env):
    engine = CollectionEngine(config(device[1]), environ=env)
    with SessionLocal.begin() as db:
        db.get(Device, device[0]).ip_address = "192.0.2.11"
    assert engine.run_due() == 1
    assert engine.status()[0]["last_outcome"] == "identity_changed"


@pytest.mark.parametrize("collector", ["snmp", "routeros"])
def test_collector_rechecks_identity_before_io(device, env, monkeypatch, collector):
    from app.services.collection_profiles import resolve_profiles
    profile, cfg = resolve_profiles(config(device[1], collectors=(collector,)), env)[0]
    monkeypatch.setattr(snmp, "collect", lambda *a, **k: pytest.fail("unexpected network I/O"))
    monkeypatch.setattr(routeros, "collect_router", lambda *a, **k: pytest.fail("unexpected network I/O"))
    fn = snmp.discover_device if collector == "snmp" else routeros.discover_router
    with pytest.raises(ValueError, match="Collection target changed"):
        fn(device[0], cfg, expected_identity=(device[1], "192.0.2.11"))
