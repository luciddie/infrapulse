"""Normalize legacy LLDP-MIB observations without guessing identity."""
from dataclasses import dataclass
from ipaddress import ip_address
from typing import Mapping

Index = tuple[int, ...]
Columns = Mapping[str, Mapping[Index, object]]


@dataclass(frozen=True)
class LocalPort:
    number: int
    subtype: int
    identifier: bytes
    description: str | None


@dataclass(frozen=True)
class Neighbor:
    local_port: LocalPort
    remote_chassis_id: str
    remote_port_id: str
    remote_system_name: str | None
    remote_management_address: str | None


@dataclass(frozen=True)
class NormalizedNeighbors:
    neighbors: tuple[Neighbor, ...]
    rejected: int


def _text(value: object, limit: int = 255) -> str | None:
    if not isinstance(value, bytes):
        return None
    value = value.decode("utf-8", errors="replace")
    return "".join(ch for ch in value if ch.isprintable()).strip()[:limit] or None


def _identifier(subtype: object, value: object, *, chassis: bool) -> str | None:
    if type(subtype) is not int or not 1 <= subtype <= 7:
        return None
    if not isinstance(value, bytes) or not 1 <= len(value) <= 255:
        return None
    mac_type, network_type = (4, 5) if chassis else (3, 4)
    if subtype == mac_type:
        if len(value) != 6 or value == bytes(6) or value[0] & 1:
            return None
        return "mac:" + ":".join(f"{part:02X}" for part in value)
    if subtype == network_type:
        if (value[0] == 1 and len(value) == 5) or (value[0] == 2 and len(value) == 17):
            return "ip:" + str(ip_address(value[1:]))
        return None
    # Lossless encoding: no trimming, case folding or ambiguous text decoding.
    # Longer identifiers cannot be represented in the existing database schema.
    encoded = f"type{subtype}:hex:{value.hex()}"
    return encoded if len(encoded) <= 255 else None


def _index_valid(key: object, size: int) -> bool:
    return (isinstance(key, tuple) and len(key) == size
            and all(type(part) is int and 0 <= part <= 4294967295 for part in key)
            and all(1 <= part <= 2147483647 for part in (key if size == 1 else key[1:])))


def normalize_neighbors(
    local: Columns, remote: Columns,
    management: Mapping[Index, object],
    *, max_rows: int = 512,
) -> NormalizedNeighbors:
    """Join exact LLDP table indexes; preserve unresolved typed identifiers.

    TimeMark is an index, not an absolute observation time or a TTL.
    Multiple management addresses are deliberately left ambiguous.
    """
    if not 1 <= max_rows <= 4096:
        raise ValueError("Invalid LLDP row limit")
    local_keys = set()
    remote_keys = set()
    for tables, keys, size in ((local, local_keys, 1), (remote, remote_keys, 3)):
        for column in tables.values():
            for key in column:
                if not _index_valid(key, size):
                    raise ValueError("Invalid LLDP index")
                keys.add(key)
                if len(keys) > max_rows:
                    raise ValueError("LLDP row limit exceeded")
    if len(management) > max_rows:
        raise ValueError("LLDP management row limit exceeded")

    ports = {}
    for key in local_keys:
        subtype = local.get("lldpLocPortIdSubtype", {}).get(key)
        value = local.get("lldpLocPortId", {}).get(key)
        if _identifier(subtype, value, chassis=False) is not None:
            ports[key[0]] = LocalPort(
                key[0], subtype, value,
                _text(local.get("lldpLocPortDesc", {}).get(key)),
            )

    addresses = {}
    for key in management:
        if (not isinstance(key, tuple) or len(key) < 6
                or not _index_valid(key[:3], 3)
                or any(type(part) is not int for part in key[3:])
                or key[4] != len(key) - 5
                or any(not 0 <= part <= 255 for part in key[5:])):
            raise ValueError("Invalid LLDP management index")
        if (key[3], key[4]) not in ((1, 4), (2, 16)):
            continue
        address = ip_address(bytes(key[5:]))
        if address.is_unspecified or address.is_multicast or address.is_loopback or address.is_link_local:
            continue
        addresses.setdefault(key[:3], set()).add(str(address))

    def get(name, key):
        return remote.get(name, {}).get(key)

    result = []
    rejected = 0
    for key in sorted(remote_keys):
        port = ports.get(key[1])
        chassis = _identifier(get("lldpRemChassisIdSubtype", key),
                              get("lldpRemChassisId", key), chassis=True)
        remote_port = _identifier(get("lldpRemPortIdSubtype", key),
                                   get("lldpRemPortId", key), chassis=False)
        if port is None or chassis is None or remote_port is None:
            rejected += 1
            continue
        candidates = addresses.get(key, set())
        result.append(Neighbor(
            local_port=port, remote_chassis_id=chassis, remote_port_id=remote_port,
            remote_system_name=_text(get("lldpRemSysName", key)),
            remote_management_address=next(iter(candidates)) if len(candidates) == 1 else None,
        ))
    return NormalizedNeighbors(tuple(result), rejected)
