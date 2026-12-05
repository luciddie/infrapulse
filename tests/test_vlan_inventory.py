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
