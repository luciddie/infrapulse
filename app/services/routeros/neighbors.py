"""Normalize RouterOS neighbor cache without inferring physical links."""
from dataclasses import dataclass
from ipaddress import ip_address
import re

from app.services.routeros.client import RouterOsClient
from app.services.routeros.interfaces import mac_value
from app.services.routeros.resources import text_value


@dataclass(frozen=True)
class RouterNeighbor:
    local_interface: str
    remote_mac: str | None
    remote_addresses: tuple[str, ...]
    remote_system_name: str | None
    remote_interface: str | None
    platform: str | None
    version: str | None
    protocols: tuple[str, ...]


@dataclass(frozen=True)
class NeighborSnapshot:
    neighbors: tuple[RouterNeighbor, ...]
    rejected: int


def _name(value):
    if isinstance(value, str) and 1 <= len(value) <= 255 and value.isprintable():
        return value
    return None


def _addresses(row):
    addresses = set()
    for field in ("address", "address6"):
        value = row.get(field)
        if not isinstance(value, str) or len(value) > 1024:
            continue
        for item in value.split(","):
            try:
                address = ip_address(item.strip())
            except ValueError:
                continue
            if (address.is_unspecified or address.is_loopback or address.is_multicast
                    or address.is_link_local or getattr(address, "scope_id", None)):
                continue
            addresses.add(str(address))
    return tuple(sorted(addresses))


def _protocols(value):
    if not isinstance(value, str) or len(value) > 128:
        return ()
    return tuple(sorted(set(re.split(r"[,\s]+", value.lower())) & {"lldp", "mndp", "cdp"}))


def normalize_neighbors(rows, interface_names):
    """Preserve advertised evidence; no fallback to hostname or guessed port."""
    names = set(interface_names)
    observations = []
    seen = set()
    rejected = 0
    for row in rows:
        local = _name(row.get("interface"))
        mac = mac_value(row.get("mac-address"))
        addresses = _addresses(row)
        if local not in names or (mac is None and not addresses):
            rejected += 1
            continue
        observation = RouterNeighbor(
            local_interface=local,
            remote_mac=mac,
            remote_addresses=addresses,
            remote_system_name=text_value(row.get("identity")),
            remote_interface=_name(row.get("interface-name")),
            platform=text_value(row.get("platform")),
            version=text_value(row.get("version")),
            protocols=_protocols(row.get("discovered-by")),
        )
        if observation not in seen:
            observations.append(observation)
            seen.add(observation)
    return NeighborSnapshot(tuple(observations), rejected)


async def collect_neighbors(client: RouterOsClient, interface_names) -> NeighborSnapshot:
    return normalize_neighbors(await client.read("neighbors"), interface_names)
