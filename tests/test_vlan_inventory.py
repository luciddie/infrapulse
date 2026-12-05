from contextlib import asynccontextmanager
import asyncio

import pytest

from app.services.routeros import vlan_inventory as vlan
from app.services.routeros.client import RouterOsFailure


def fixture():
    return dict(zip(vlan.RESOURCES, [
        [{"name": "ether1", "type": "ether", "disabled": "false"}],
        [{"name": "bridge", "disabled": "false", "vlan-filtering": "true"}],
        [{"bridge": "bridge", "interface": "ether1", "pvid": "10", "disabled": "false"}],
        [{"bridge": "bridge", "vlan-ids": "10,20-23,30,30", "tagged": "ether1,bridge,ether1",
          "untagged": "", "current-tagged": "bridge", "dynamic": "false"}],
        [{"name": "vlan10", "interface": "bridge", "vlan-id": "10", "disabled": "false"}],
    ]))


def test_normalization_preserves_unknown_and_current_evidence():
    result = vlan.normalize_inventory(fixture())["resources"]
    row = result[vlan.RESOURCES[3]][0]
    assert row["vlan_ids"] == [10, 20, 21, 22, 23, 30]
    assert row["tagged"] == ["bridge", "ether1"]
    assert row["untagged"] == []
    assert row["current_tagged"] == ["bridge"]
    assert row["current_untagged"] is None
    assert row["dynamic"] is False
    assert result[vlan.RESOURCES[2]][0]["inactive"] is None


@pytest.mark.parametrize("value", ["0", "4095", "23-20", "10,,20", "1-2-3", True])
def test_bad_vid(value):
    rows = fixture()
    rows[vlan.RESOURCES[3]][0]["vlan-ids"] = value
    with pytest.raises(RouterOsFailure, match="protocol"):
        vlan.normalize_inventory(rows)


def test_expansion_limit(monkeypatch):
    monkeypatch.setattr(vlan, "MAX_EXPANDED", 20)
    with pytest.raises(RouterOsFailure, match="limit"):
        vlan.normalize_inventory(fixture())


def test_duplicate_rows_and_missing_required_field():
    rows = fixture()
    rows[vlan.RESOURCES[3]] *= 2
    assert len(vlan.normalize_inventory(rows)["resources"][vlan.RESOURCES[3]]) == 2
    del rows[vlan.RESOURCES[2]][0]["pvid"]
    with pytest.raises(RouterOsFailure, match="protocol"):
        vlan.normalize_inventory(rows)


def test_collector_fixed_resources_and_failure(monkeypatch):
    calls = []
    class Config:
        def authorize_target(self, target):
            assert target == "192.0.2.1"
    class Client:
        async def read(self, resource):
            calls.append(resource)
            return fixture()[resource]
    @asynccontextmanager
    async def open_client(config, target):
        yield Client()
    monkeypatch.setattr(vlan, "open_client", open_client)
    observation = asyncio.run(vlan.collect_vlan_inventory(Config(), "192.0.2.1"))
    assert calls == list(vlan.RESOURCES)
    assert observation.finished_at >= observation.started_at
    async def fail(self, resource):
        raise RouterOsFailure("transport")
    monkeypatch.setattr(Client, "read", fail)
    with pytest.raises(RouterOsFailure, match="transport"):
        asyncio.run(vlan.collect_vlan_inventory(Config(), "192.0.2.1"))


def test_analysis_bridge_scope_cpu_and_unknown_flags():
    from app.services.vlan_intelligence import analyze_inventory
    raw = fixture()
    raw[vlan.RESOURCES[1]].append({"name": "other", "disabled": False, "vlan-filtering": False})
    raw[vlan.RESOURCES[3]].append({"bridge": "other", "vlan-ids": "10", "untagged": "ether1"})
    result = analyze_inventory(vlan.normalize_inventory(raw))
    assert {"bridge": "other", "vlan_id": 10} in result["domains"]
    cpu = next(m for m in result["memberships"] if m["bridge"] == "bridge" and m["interface"] == "bridge")
    assert cpu["bridge_cpu"]
    other = next(m for m in result["memberships"] if m["bridge"] == "other")
    assert other["evidence"] == [{"mode": "untagged", "dynamic": None, "disabled": None}]
    codes = {f["code"] for f in result["findings"]}
    assert "vlan_filtering_disabled" in codes
    assert "pvid_membership_review" not in codes


def test_analysis_overlap_and_pvid_review():
    from app.services.vlan_intelligence import analyze_inventory
    raw = fixture()
    raw[vlan.RESOURCES[2]][0].update(inactive=False, dynamic=False)
    row = raw[vlan.RESOURCES[3]][0]
    row.update({"disabled": False, "current-untagged": "", "untagged": "ether1"})
    result = analyze_inventory(vlan.normalize_inventory(raw))
    codes = {f["code"] for f in result["findings"]}
    assert "configured_tagged_untagged_overlap" in codes
    assert "multiple_configured_untagged_vlans" in codes
    assert "pvid_membership_review" not in codes
    row["untagged"] = ""
    result = analyze_inventory(vlan.normalize_inventory(raw))
    assert "pvid_membership_review" in {f["code"] for f in result["findings"]}
    del row["current-untagged"]
    result = analyze_inventory(vlan.normalize_inventory(raw))
    assert "pvid_membership_review" not in {f["code"] for f in result["findings"]}


@pytest.fixture
def stored_inventory():
    from datetime import datetime, timedelta, timezone
    from app.database import SessionLocal
    from app.models.device import Device
    from app.repositories.vlan_inventory import reserve_attempt, save_observation
    now = datetime.now(timezone.utc) - timedelta(minutes=5)
    projection = vlan.normalize_inventory(fixture())
    with SessionLocal.begin() as db:
        device = Device(ip_address="192.0.2.1")
        db.add(device)
        db.flush()
        identity = dict(device_id=device.id, device_uid=device.device_uid, expected_ip=device.ip_address)
        attempt = reserve_attempt(db, **identity, now=now, interval_seconds=60)
        observation = vlan.VlanObservation(now, now+timedelta(seconds=1), projection)
        assert save_observation(db, **identity, attempt_uid=attempt, observation=observation)
    return identity, now, attempt, projection


def test_failed_capture_preserves_inventory_and_fences_old_attempt(stored_inventory):
    from datetime import timedelta
    from app.database import SessionLocal
    from app.models.vlan_inventory import VlanInventoryRecord
    from app.repositories.vlan_inventory import reserve_attempt, finish_error, save_observation
    identity, now, old, projection = stored_inventory
    uid = identity["device_uid"]
    with SessionLocal.begin() as db:
        assert reserve_attempt(db, **identity, now=now+timedelta(seconds=30), interval_seconds=60) is None
        new = reserve_attempt(db, **identity, now=now+timedelta(seconds=60), interval_seconds=60)
        assert new != old
        assert not finish_error(db, device_uid=uid, attempt_uid=old, now=now+timedelta(seconds=61), code="timeout")
        assert finish_error(db, device_uid=uid, attempt_uid=new, now=now+timedelta(seconds=61), code="timeout")
        record = db.get(VlanInventoryRecord, uid)
        assert record.outcome == "error"
        assert record.projection == projection
        assert record.observed_finished_at == now+timedelta(seconds=1)


def test_api_auth_filters_and_reassigned_ip(stored_inventory, monkeypatch):
    from fastapi.testclient import TestClient
    from pydantic import SecretStr
    from app.main import app
    from app.config import settings
    from app.database import SessionLocal
    from app.models.device import Device
    identity, _, _, _ = stored_inventory
    path = "/api/vlan-inventory"
    base = path + "/" + str(identity["device_uid"])
    client = TestClient(app)
    monkeypatch.setattr(settings, "api_auth_enabled", False)
    assert client.get(path).status_code == 403
    monkeypatch.setattr(settings, "api_auth_enabled", True)
    monkeypatch.setattr(settings, "api_key", SecretStr("fixture-key"))
    assert client.get(path).status_code == 401
    headers = {"X-API-Key": "fixture-key"}
    response = client.get(path, headers=headers)
    assert response.status_code == 200 and response.headers["cache-control"] == "no-store"
    assert response.json()["total"] == 1
    assert "projection" not in response.json()["devices"][0]
    response = client.get(base+"/memberships?vlan_id=10&bridge=bridge&limit=1", headers=headers)
    assert response.status_code == 200
    assert response.json()["total"] == 2 and len(response.json()["items"]) == 1
    assert client.get(base+"/memberships?vlan_id=4095", headers=headers).status_code == 422
    assert client.get(base+"/summary", headers=headers).json()["counts"]["domains"] == 6
    with SessionLocal.begin() as db:
        db.get(Device, identity["device_id"]).ip_address = "192.0.2.2"
    result = client.get(base+"/summary", headers=headers).json()
    assert result["counts"] is None
    assert result["observation"]["outcome"] == "identity_changed"
    assert client.get(base+"/memberships", headers=headers).json()["items"] == []


def test_scheduler_rotation_and_disabled_profiles():
    from app.services.vlan_scheduler import VlanScheduler
    from app.services.vlan_profiles import load_vlan_profiles, resolve_vlan_profiles
    assert resolve_vlan_profiles(load_vlan_profiles('{"enabled":false}'), environ={}) == ()
    with pytest.raises(ValueError, match="Invalid VLAN profiles"):
        load_vlan_profiles('{"enabled":true}')
    clock = [0]
    calls = []
    def runner(profile, config, *, can_dispatch):
        assert can_dispatch()
        calls.append(profile)
        return "success"
    scheduler = VlanScheduler([("first", None), ("second", None)], clock=lambda: clock[0], runner=runner)
    assert scheduler.run_due(can_dispatch=lambda: False) is None
    assert scheduler.run_due() == "success"
    assert scheduler.run_due() is None
    clock[0] = 60
    assert scheduler.run_due() == "success"
    assert calls == ["first", "second"]
