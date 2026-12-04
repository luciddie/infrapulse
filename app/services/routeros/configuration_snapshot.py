"""Versioned, confidential RouterOS configuration observations, not restore files."""
import json
from datetime import datetime, timezone
from dataclasses import dataclass, field
from ipaddress import IPv4Interface

from app.services.routeros.client import open_client, RouterOsFailure
from app.services.routeros.config import RouterOsConfig

SCHEMA_VERSION = 1
MAX_PAYLOAD = 2 * 1024 * 1024
RESOURCE_NAMES = (
    "config_interfaces", "config_bridges", "config_bridge_ports",
    "config_bridge_vlans", "config_vlans", "config_ipv4",
)


def _fail():
    return RouterOsFailure("protocol")


def _name(value):
    if not isinstance(value, str) or not 1 <= len(value) <= 255 or not value.isprintable():
        raise _fail()
    return value


def _boolean(value):
    if value == "true" or value is True:
        return True
    if value == "false" or value is False:
        return False
    raise _fail()


def _vlan_id(value):
    if type(value) is int:
        number = value
    elif isinstance(value, str) and 1 <= len(value) <= 4 and value.isascii() and value.isdigit():
        number = int(value)
    else:
        raise _fail()
    if not 1 <= number <= 4094:
        raise _fail()
    return number


def _members(value):
    if not isinstance(value, str) or len(value) > 65536:
        raise _fail()
    return sorted(set(_name(v) for v in value.split(","))) if value else []


def _vlan_ids(value):
    if not isinstance(value, str) or not value or len(value) > 32768:
        raise _fail()
    result = set()
    for item in value.split(","):
        parts = item.split("-")
        if len(parts) == 1:
            result.add(_vlan_id(parts[0]))
        elif len(parts) == 2:
            start, end = map(_vlan_id, parts)
            if start > end:
                raise _fail()
            result.update(range(start, end + 1))
        else:
            raise _fail()
    return sorted(result)


def _address(value):
    if not isinstance(value, str) or "/" not in value or len(value) > 32:
        raise _fail()
    try:
        return str(IPv4Interface(value))
    except ValueError:
        raise _fail() from None


def normalize_resource(resource, rows):
    """Reject missing required evidence; ignore all fields outside the contract."""
    if resource not in RESOURCE_NAMES or not isinstance(rows, list) or len(rows) > 4096:
        raise _fail()
    result = []
    for row in rows:
        if not isinstance(row, dict):
            raise _fail()
        if resource in ("config_interfaces", "config_bridge_ports", "config_bridge_vlans", "config_ipv4"):
            if _boolean(row.get("dynamic")):
                continue
        if resource == "config_interfaces":
            item = {"name": _name(row.get("name")), "type": _name(row.get("type")),
                    "disabled": _boolean(row.get("disabled"))}
        elif resource == "config_bridges":
            item = {"name": _name(row.get("name")), "disabled": _boolean(row.get("disabled")),
                    "vlan_filtering": _boolean(row.get("vlan-filtering"))}
        elif resource == "config_bridge_ports":
            item = {"bridge": _name(row.get("bridge")), "interface": _name(row.get("interface")),
                    "pvid": _vlan_id(row.get("pvid")), "disabled": _boolean(row.get("disabled"))}
        elif resource == "config_bridge_vlans":
            item = {"bridge": _name(row.get("bridge")), "vlan_ids": _vlan_ids(row.get("vlan-ids")),
                    "tagged": _members(row.get("tagged", "")), "untagged": _members(row.get("untagged", ""))}
        elif resource == "config_vlans":
            item = {"name": _name(row.get("name")), "interface": _name(row.get("interface")),
                    "vlan_id": _vlan_id(row.get("vlan-id")), "disabled": _boolean(row.get("disabled"))}
        else:
            item = {"address": _address(row.get("address")), "interface": _name(row.get("interface")),
                    "disabled": _boolean(row.get("disabled"))}
        result.append(item)
    # These selected resources are represented as unordered observations,
    # not command sequences. Preserve duplicate rows rather than hiding them.
    return sorted(result, key=lambda x: json.dumps(x, sort_keys=True, ensure_ascii=True))


def canonical_snapshot(resources):
    if not isinstance(resources, dict) or set(resources) != set(RESOURCE_NAMES):
        raise _fail()
    normalized = {}
    total = 0
    for resource in RESOURCE_NAMES:
        rows = normalize_resource(resource, resources[resource])
        total += len(json.dumps(rows, sort_keys=True, ensure_ascii=True, separators=(",", ":")))
        if total > MAX_PAYLOAD:
            raise RouterOsFailure("limit")
        normalized[resource] = rows
    if not normalized["config_interfaces"]:
        raise _fail()
    payload = json.dumps({"schema_version": SCHEMA_VERSION, "resources": normalized},
                         sort_keys=True, ensure_ascii=True, separators=(",", ":")).encode("utf-8")
    if len(payload) > MAX_PAYLOAD:
        raise RouterOsFailure("limit")
    return payload


@dataclass(frozen=True)
class ConfigurationSnapshot:
    started_at: datetime
    finished_at: datetime
    payload: bytes = field(repr=False)


async def capture_configuration(config: RouterOsConfig, target: str) -> ConfigurationSnapshot:
    """All resources must succeed. No device writes, logs, or plaintext files."""
    config.authorize_target(target)
    started = datetime.now(timezone.utc)
    resources = {}
    async with open_client(config, target) as client:
        for resource in RESOURCE_NAMES:
            resources[resource] = await client.read(resource)
        payload = canonical_snapshot(resources)
    return ConfigurationSnapshot(started, datetime.now(timezone.utc), payload)
