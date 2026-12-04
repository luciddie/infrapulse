import json
from contextlib import asynccontextmanager

import pytest

from app.services.routeros import configuration_snapshot as snapshot
from app.services.routeros.client import RouterOsFailure


def fixture():
    return {
        "config_interfaces": [{"name": "ether1", "type": "ether", "disabled": "false", "dynamic": "false", "password": "discard-me"}],
        "config_bridges": [{"name": "bridge", "disabled": "false", "vlan-filtering": "true"}],
        "config_bridge_ports": [{"bridge": "bridge", "interface": "ether1", "pvid": "10", "disabled": "false", "dynamic": "false"}],
        "config_bridge_vlans": [{"bridge": "bridge", "vlan-ids": "10,20-22", "tagged": "ether2,ether1", "untagged": "", "dynamic": "false"}],
        "config_vlans": [{"name": "vlan10", "interface": "bridge", "vlan-id": "10", "disabled": "false"}],
        "config_ipv4": [{"address": "192.0.2.1/24", "interface": "vlan10", "disabled": "false", "dynamic": "false"}],
    }


def test_canonical_snapshot_excludes_extra_and_dynamic_fields():
    data = fixture()
    data["config_ipv4"].append({"dynamic": "true", "address": "198.51.100.1/24"})
    payload = snapshot.canonical_snapshot(data)
    assert b"discard-me" not in payload and b"198.51.100.1" not in payload
    parsed = json.loads(payload)
    assert parsed["schema_version"] == 1
    assert parsed["resources"]["config_bridge_vlans"][0]["vlan_ids"] == [10, 20, 21, 22]
    assert parsed["resources"]["config_bridge_vlans"][0]["tagged"] == ["ether1", "ether2"]
    data["config_bridge_vlans"][0]["tagged"] = "ether1,ether2"
    assert snapshot.canonical_snapshot(data) == payload


@pytest.mark.parametrize("resource,field,value", [
    ("config_interfaces", "dynamic", None),
    ("config_interfaces", "disabled", "unknown"),
    ("config_bridge_ports", "pvid", "4095"),
    ("config_bridge_vlans", "vlan-ids", "22-20"),
    ("config_vlans", "vlan-id", True),
    ("config_ipv4", "address", "::1/128"),
    ("config_ipv4", "address", "192.0.2.1"),
    ("config_bridges", "name", ["bridge"]),
])
def test_malformed_resource_rejected(resource, field, value):
    data = fixture()
    data[resource][0][field] = value
    with pytest.raises(RouterOsFailure, match="protocol"):
        snapshot.canonical_snapshot(data)


def test_missing_resource_and_empty_inventory_rejected():
    data = fixture()
    del data["config_ipv4"]
    with pytest.raises(RouterOsFailure, match="protocol"):
        snapshot.canonical_snapshot(data)
    data = fixture()
    data["config_interfaces"] = []
    with pytest.raises(RouterOsFailure, match="protocol"):
        snapshot.canonical_snapshot(data)


def test_payload_bound(monkeypatch):
    monkeypatch.setattr(snapshot, "MAX_PAYLOAD", 128)
    with pytest.raises(RouterOsFailure, match="limit"):
        snapshot.canonical_snapshot(fixture())


def test_capture_all_resources_or_fail(monkeypatch):
    import asyncio
    from types import SimpleNamespace
    calls = []

    class Client:
        async def read(self, resource):
            calls.append(resource)
            if resource == "config_ipv4":
                raise RouterOsFailure("unsupported")
            return fixture()[resource]

    @asynccontextmanager
    async def open_fake(config, target):
        yield Client()

    monkeypatch.setattr(snapshot, "open_client", open_fake)
    config = SimpleNamespace(authorize_target=lambda target: target)
    with pytest.raises(RouterOsFailure, match="unsupported"):
        asyncio.run(snapshot.capture_configuration(config, "192.0.2.1"))
    assert calls == list(snapshot.RESOURCE_NAMES)
