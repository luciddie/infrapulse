"""Independent VLAN evidence, not effective forwarding or backup contents."""
from dataclasses import dataclass, field
from datetime import datetime, timezone
import json

from app.services.routeros.client import open_client, RouterOsFailure

SCHEMA_VERSION = 1
MAX_ROWS = 4096
MAX_EXPANDED = 32768
MAX_PAYLOAD = 2 * 1024 * 1024
RESOURCES = (
    "vlan_interfaces_inventory", "vlan_bridges_inventory",
    "vlan_ports_inventory", "vlan_membership_inventory", "vlan_logical_inventory",
)


def _invalid():
    return RouterOsFailure("protocol")


def _name(value):
    if type(value) is not str or not 1 <= len(value) <= 255 or not value.isprintable():
        raise _invalid()
    return value


def _boolean(value):
    if value is True or value == "true":
        return True
    if value is False or value == "false":
        return False
    raise _invalid()


def _optional(row, field, parser):
    # Missing is unknown; explicit empty membership is a known empty list.
    return parser(row[field]) if field in row else None


def _vid(value):
    if type(value) is str and 1 <= len(value) <= 4 and value.isascii() and value.isdigit():
        value = int(value)
    if type(value) is not int or not 1 <= value <= 4094:
        raise _invalid()
    return value


def _vids(value):
    if type(value) is not str or not value or len(value) > 32768:
        raise _invalid()
    ids = set()
    budget = 0
    for part in value.split(","):
        pieces = part.split("-")
        if len(pieces) not in (1, 2):
            raise _invalid()
        start = _vid(pieces[0])
        end = _vid(pieces[-1])
        if start > end:
            raise _invalid()
        budget += end - start + 1
        if budget > MAX_EXPANDED:
            raise RouterOsFailure("limit")
        ids.update(range(start, end + 1))
    return sorted(ids)


def _members(value):
    if type(value) is not str or len(value) > 65536:
        raise _invalid()
    return sorted({_name(part) for part in value.split(",")}) if value else []


def _row(resource, row):
    if type(row) is not dict:
        raise _invalid()
    if resource == RESOURCES[0]:
        return {"name": _name(row.get("name")), "type": _name(row.get("type")),
                "disabled": _boolean(row.get("disabled")),
                "dynamic": _optional(row, "dynamic", _boolean)}
    if resource == RESOURCES[1]:
        return {"name": _name(row.get("name")), "disabled": _boolean(row.get("disabled")),
                "vlan_filtering": _boolean(row.get("vlan-filtering"))}
    if resource == RESOURCES[2]:
        return {"bridge": _name(row.get("bridge")), "interface": _name(row.get("interface")),
                "pvid": _vid(row.get("pvid")), "disabled": _boolean(row.get("disabled")),
                "inactive": _optional(row, "inactive", _boolean),
                "dynamic": _optional(row, "dynamic", _boolean)}
    if resource == RESOURCES[3]:
        result = {"bridge": _name(row.get("bridge")), "vlan_ids": _vids(row.get("vlan-ids")),
                  "dynamic": _optional(row, "dynamic", _boolean),
                  "disabled": _optional(row, "disabled", _boolean)}
        for key in ("tagged", "untagged", "current-tagged", "current-untagged"):
            result[key.replace("-", "_")] = _optional(row, key, _members)
        return result
    return {"name": _name(row.get("name")), "interface": _name(row.get("interface")),
            "vlan_id": _vid(row.get("vlan-id")), "disabled": _boolean(row.get("disabled"))}


def normalize_inventory(resources):
    """Preserve duplicate rows, missing optional fields and bridge-scoped evidence.

    Charge prospective expansion before materializing any per-VID membership
    records. The projection retains compressed VID lists, never cross products.
    """
    if type(resources) is not dict or set(resources) != set(RESOURCES):
        raise _invalid()
    result = {}
    expanded = 0
    size = 0
    for resource in RESOURCES:
        rows = resources[resource]
        if type(rows) is not list or len(rows) > MAX_ROWS:
            raise _invalid()
        normalized = []
        for raw in rows:
            row = _row(resource, raw)
            if resource == RESOURCES[3]:
                expanded += len(row["vlan_ids"]) * (1 + sum(
                    len(row[key] or ()) for key in ("tagged", "untagged", "current_tagged", "current_untagged")))
                if expanded > MAX_EXPANDED:
                    raise RouterOsFailure("limit")
            encoded = json.dumps(row, sort_keys=True, ensure_ascii=True, separators=(",", ":"))
            size += len(encoded) + 1
            if size > MAX_PAYLOAD:
                raise RouterOsFailure("limit")
            normalized.append((encoded, row))
        result[resource] = [row for _, row in sorted(normalized, key=lambda pair: pair[0])]
    if not result[RESOURCES[0]]:
        raise _invalid()
    projection = {"schema_version": SCHEMA_VERSION, "resources": result}
    if len(json.dumps(projection, ensure_ascii=True, separators=(",", ":"))) > MAX_PAYLOAD:
        raise RouterOsFailure("limit")
    return projection


@dataclass(frozen=True)
class VlanObservation:
    started_at: datetime
    finished_at: datetime
    projection: dict = field(repr=False)


async def collect_vlan_inventory(config, target: str) -> VlanObservation:
    """Five fixed GET resources; all must succeed before a projection exists."""
    config.authorize_target(target)
    started = datetime.now(timezone.utc)
    resources = {}
    async with open_client(config, target) as client:
        for resource in RESOURCES:
            resources[resource] = await client.read(resource)
        projection = normalize_inventory(resources)
    return VlanObservation(started, datetime.now(timezone.utc), projection)
