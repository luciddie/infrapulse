"""Pure, bounded comparison of confidential normalized RouterOS snapshots."""
import json
from collections import Counter
from dataclasses import dataclass, field
from ipaddress import IPv4Interface

from app.services.routeros.configuration_snapshot import MAX_PAYLOAD, RESOURCE_NAMES

MAX_DETAIL_BYTES = 8 * 1024 * 1024


class ConfigurationDiffError(ValueError):
    """Fixed error message; never include configuration values."""


def _invalid():
    return ConfigurationDiffError("Invalid configuration snapshot")


def _name(value):
    return type(value) is str and 1 <= len(value) <= 255 and value.isprintable()


def _bool(value):
    return type(value) is bool


def _vid(value):
    return type(value) is int and 1 <= value <= 4094


def _vids(value):
    return (type(value) is list and 1 <= len(value) <= 4094
            and all(_vid(v) for v in value) and value == sorted(set(value)))


def _members(value):
    return (type(value) is list and len(value) <= 32768
            and all(_name(v) and "," not in v for v in value)
            and value == sorted(set(value))
            and sum(map(len, value)) + max(0, len(value)-1) <= 65536)


def _address(value):
    if type(value) is not str or len(value) > 32 or "/" not in value:
        return False
    try:
        return str(IPv4Interface(value)) == value
    except ValueError:
        return False


FIELDS = {
    "config_interfaces": {"name": _name, "type": _name, "disabled": _bool},
    "config_bridges": {"name": _name, "disabled": _bool, "vlan_filtering": _bool},
    "config_bridge_ports": {"bridge": _name, "interface": _name, "pvid": _vid, "disabled": _bool},
    "config_bridge_vlans": {"bridge": _name, "vlan_ids": _vids, "tagged": _members, "untagged": _members},
    "config_vlans": {"name": _name, "interface": _name, "vlan_id": _vid, "disabled": _bool},
    "config_ipv4": {"address": _address, "interface": _name, "disabled": _bool},
}
KEYS = {
    "config_interfaces": ("name",),
    "config_bridges": ("name",),
    "config_bridge_ports": ("bridge", "interface"),
    "config_bridge_vlans": ("bridge", "vlan_ids"),
    "config_vlans": ("name",),
    "config_ipv4": ("interface", "address"),
}


def _unique_pairs(pairs):
    result = {}
    for key, value in pairs:
        if key in result:
            raise _invalid()
        result[key] = value
    return result


def read_snapshot(payload: bytes):
    """Read schema v1 normalized content, without accepting extra fields."""
    if type(payload) is not bytes or not 1 <= len(payload) <= MAX_PAYLOAD:
        raise _invalid()
    try:
        parsed = json.loads(payload.decode("utf-8"), object_pairs_hook=_unique_pairs)
        if (type(parsed) is not dict or set(parsed) != {"schema_version", "resources"}
                or type(parsed["schema_version"]) is not int or parsed["schema_version"] != 1):
            raise _invalid()
        resources = parsed["resources"]
        if type(resources) is not dict or set(resources) != set(RESOURCE_NAMES):
            raise _invalid()
        for resource, fields in FIELDS.items():
            rows = resources[resource]
            if type(rows) is not list or len(rows) > 4096:
                raise _invalid()
            for row in rows:
                if type(row) is not dict or set(row) != set(fields):
                    raise _invalid()
                if not all(check(row[name]) for name, check in fields.items()):
                    raise _invalid()
        if not resources["config_interfaces"]:
            raise _invalid()
        return resources
    except (ValueError, TypeError, RecursionError, UnicodeError):
        raise _invalid() from None


def _canonical(row):
    return json.dumps(row, sort_keys=True, ensure_ascii=True, separators=(",", ":"))


def _key(resource, row):
    return tuple(tuple(row[k]) if isinstance(row[k], list) else row[k] for k in KEYS[resource])


@dataclass(frozen=True)
class DiffResult:
    counts: dict
    details: dict | None = field(default=None, repr=False)

    @property
    def totals(self):
        return {kind: sum(row[kind] for row in self.counts.values())
                for kind in ("added", "removed", "modified")}

    @property
    def changed(self):
        return any(self.totals.values())

    def detail_bytes(self):
        if self.details is None:
            raise ConfigurationDiffError("Details not requested")
        data = _canonical({"schema_version": 1, "counts": self.counts, "changes": self.details}).encode("ascii")
        if len(data) > MAX_DETAIL_BYTES:
            raise ConfigurationDiffError("Comparison detail limit exceeded")
        return data


def compare_snapshots(previous: bytes, current: bytes, *, include_details=False) -> DiffResult:
    """Cancel exact rows first; pair modifications only for unique original keys."""
    before, after = read_snapshot(previous), read_snapshot(current)
    counts, details = {}, {} if include_details else None
    for resource in RESOURCE_NAMES:
        old, new = before[resource], after[resource]
        old_keys = Counter(_key(resource, row) for row in old)
        new_keys = Counter(_key(resource, row) for row in new)
        old_rows = Counter(_canonical(row) for row in old)
        new_rows = Counter(_canonical(row) for row in new)
        removed = old_rows - new_rows
        added = new_rows - old_rows
        unique_old = {_key(resource, row): _canonical(row) for row in old
                      if old_keys[_key(resource, row)] == 1}
        unique_new = {_key(resource, row): _canonical(row) for row in new
                      if new_keys[_key(resource, row)] == 1}
        modified = []
        modified_count = 0
        for key in sorted(unique_old.keys() & unique_new.keys()):
            left, right = unique_old[key], unique_new[key]
            if removed[left] and added[right]:
                removed[left] -= 1
                added[right] -= 1
                modified_count += 1
                if include_details:
                    modified.append({"before": json.loads(left), "after": json.loads(right)})
        counts[resource] = {"added": sum(added.values()), "removed": sum(removed.values()),
                            "modified": modified_count}
        if details is not None:
            details[resource] = {
                "added": [json.loads(row) for row in sorted(added) for _ in range(added[row])],
                "removed": [json.loads(row) for row in sorted(removed) for _ in range(removed[row])],
                "modified": modified,
            }
    return DiffResult(counts, details)
