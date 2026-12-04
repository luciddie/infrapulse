import copy
import json

import pytest

from app.services.configuration_diff import compare_snapshots, read_snapshot, ConfigurationDiffError
from app.services.routeros.configuration_snapshot import canonical_snapshot


def raw():
    return {
        "config_interfaces": [{"name": "ether1", "type": "ether", "disabled": "false", "dynamic": "false"}],
        "config_bridges": [{"name": "bridge", "disabled": "false", "vlan-filtering": "true"}],
        "config_bridge_ports": [{"bridge": "bridge", "interface": "ether1", "pvid": "10", "disabled": "false", "dynamic": "false"}],
        "config_bridge_vlans": [{"bridge": "bridge", "vlan-ids": "10,20-22", "tagged": "ether2,ether1", "untagged": "", "dynamic": "false"}],
        "config_vlans": [{"name": "vlan10", "interface": "bridge", "vlan-id": "10", "disabled": "false"}],
        "config_ipv4": [{"address": "192.0.2.1/24", "interface": "vlan10", "disabled": "false", "dynamic": "false"}],
    }


def encode(data):
    return json.dumps(data).encode()


def test_equal_snapshots_and_order_independent():
    data = raw()
    data["config_interfaces"].append(dict(data["config_interfaces"][0], name="ether2"))
    old = canonical_snapshot(data)
    other = json.loads(old)
    other["resources"]["config_interfaces"].reverse()
    result = compare_snapshots(old, encode(other))
    assert not result.changed
    assert result.totals == {"added": 0, "removed": 0, "modified": 0}
    assert result.details is None


def test_added_removed_and_modified():
    data = raw()
    old = canonical_snapshot(data)
    data["config_bridge_ports"][0]["pvid"] = "20"
    data["config_ipv4"] = []
    data["config_vlans"].append(dict(data["config_vlans"][0], name="vlan20", **{"vlan-id": "20"}))
    result = compare_snapshots(old, canonical_snapshot(data), include_details=True)
    assert result.changed
    assert result.totals == {"added": 1, "removed": 1, "modified": 1}
    change = result.details["config_bridge_ports"]["modified"][0]
    assert change["before"]["pvid"] == 10 and change["after"]["pvid"] == 20
    assert "ether1" not in repr(result)
    assert json.loads(result.detail_bytes())["counts"] == result.counts


def test_duplicates_preserve_multiplicity_and_do_not_pair_ambiguous_keys():
    data = raw()
    data["config_interfaces"] *= 2
    old = canonical_snapshot(data)
    data["config_interfaces"] = [dict(data["config_interfaces"][0], disabled="true"),
                                 dict(data["config_interfaces"][0])]
    result = compare_snapshots(old, canonical_snapshot(data), include_details=True)
    assert result.counts["config_interfaces"] == {"added": 1, "removed": 1, "modified": 0}
    data["config_interfaces"].pop()
    assert compare_snapshots(old, canonical_snapshot(data)).counts["config_interfaces"] == {
        "added": 1, "removed": 2, "modified": 0}


def test_membership_change_and_vlan_group_change():
    data = raw()
    old = canonical_snapshot(data)
    data["config_bridge_vlans"][0]["tagged"] = "ether1"
    assert compare_snapshots(old, canonical_snapshot(data)).totals["modified"] == 1
    data["config_bridge_vlans"][0]["vlan-ids"] = "10"
    assert compare_snapshots(old, canonical_snapshot(data)).totals == {
        "added": 1, "removed": 1, "modified": 0}


@pytest.mark.parametrize("resource,field,value", [
    ("config_interfaces", "disabled", "false"),
    ("config_interfaces", "name", ""),
    ("config_interfaces", "name", "bad\\nname".replace("\\n", "\n")),
    ("config_bridge_ports", "pvid", True),
    ("config_bridge_ports", "pvid", 4095),
    ("config_bridge_vlans", "vlan_ids", [20,10]),
    ("config_bridge_vlans", "vlan_ids", [10,10]),
    ("config_bridge_vlans", "tagged", ["ether1","ether1"]),
    ("config_ipv4", "address", "::1/128"),
])
def test_invalid_fields(resource, field, value):
    data = json.loads(canonical_snapshot(raw()))
    data["resources"][resource][0][field] = value
    with pytest.raises(ConfigurationDiffError, match="Invalid configuration snapshot"):
        read_snapshot(encode(data))


def test_extra_missing_and_duplicate_keys_rejected():
    original = json.loads(canonical_snapshot(raw()))
    for mutate in (
        lambda d: d.update(schema_version=True),
        lambda d: d.update(schema_version=2),
        lambda d: d["resources"].pop("config_ipv4"),
        lambda d: d["resources"]["config_interfaces"][0].update(password="fixture"),
        lambda d: d["resources"]["config_interfaces"][0].pop("disabled"),
        lambda d: d["resources"].update(config_interfaces=[]),
    ):
        data = copy.deepcopy(original)
        mutate(data)
        with pytest.raises(ConfigurationDiffError):
            read_snapshot(encode(data))
    with pytest.raises(ConfigurationDiffError):
        read_snapshot(b'{"schema_version":1,"schema_version":1,"resources":{}}')


def test_limits_and_detail_opt_in(monkeypatch):
    from app.services import configuration_diff as module
    payload = canonical_snapshot(raw())
    with pytest.raises(ConfigurationDiffError):
        compare_snapshots(payload, payload).detail_bytes()
    result = compare_snapshots(payload, payload, include_details=True)
    monkeypatch.setattr(module, "MAX_DETAIL_BYTES", 1)
    with pytest.raises(ConfigurationDiffError, match="limit"):
        result.detail_bytes()
    monkeypatch.setattr(module, "MAX_PAYLOAD", 1)
    with pytest.raises(ConfigurationDiffError):
        read_snapshot(payload)
