"""Read-only interface and bridge configuration snapshot."""
import re
from dataclasses import dataclass

from app.services.routeros.client import RouterOsClient, RouterOsFailure
from app.services.routeros.resources import text_value, uint_value

_MAC = re.compile(r"(?:[0-9A-Fa-f]{2}:){5}[0-9A-Fa-f]{2}")
_ID = re.compile(r"\*[0-9A-Fa-f]{1,32}")


def bool_value(value):
    if value is True or value == "true":
        return True
    if value is False or value == "false":
        return False
    return None


def exact_name(value):
    if isinstance(value, str) and 1 <= len(value) <= 255 and value.isprintable():
        return value
    raise RouterOsFailure("protocol")


def mac_value(value):
    if not isinstance(value, str) or not _MAC.fullmatch(value):
        return None
    if int(value[:2], 16) & 1 or value == "00:00:00:00:00:00":
        return None
    return value.upper()


def members(value):
    if value is None:
        return None
    if not isinstance(value, str) or len(value) > 65536:
        raise RouterOsFailure("protocol")
    if not value:
        return ()
    return tuple(dict.fromkeys(exact_name(part) for part in value.split(",")))


def vlan_ids(value):
    if not isinstance(value, str) or not value or len(value) > 32768:
        raise RouterOsFailure("protocol")
    result = set()
    for part in value.split(","):
        match = re.fullmatch(r"([0-9]{1,4})(?:-([0-9]{1,4}))?", part)
        if match is None:
            raise RouterOsFailure("protocol")
        start = int(match[1])
        end = int(match[2] or match[1])
        if not 1 <= start <= end <= 4094:
            raise RouterOsFailure("protocol")
        result.update(range(start, end + 1))
    return tuple(sorted(result))


@dataclass(frozen=True)
class RouterInterface:
    interface_key: str
    name: str
    kind: str | None
    description: str | None
    mac_address: str | None
    admin_status: str
    oper_status: str
    speed_bps: int | None = None


@dataclass(frozen=True)
class Bridge:
    name: str
    vlan_filtering: bool | None


@dataclass(frozen=True)
class BridgePort:
    bridge: str
    interface: str
    pvid: int | None
    disabled: bool | None
    inactive: bool | None


@dataclass(frozen=True)
class BridgeVlan:
    bridge: str
    vlan_ids: tuple[int, ...]
    tagged: tuple[str, ...] | None
    untagged: tuple[str, ...] | None
    current_tagged: tuple[str, ...] | None
    current_untagged: tuple[str, ...] | None


@dataclass(frozen=True)
class InterfaceSnapshot:
    interfaces: tuple[RouterInterface, ...]
    ethernet_names: tuple[str, ...]
    bridges: tuple[Bridge, ...]
    bridge_ports: tuple[BridgePort, ...]
    bridge_vlans: tuple[BridgeVlan, ...]


def normalize_interfaces(rows, ethernet, bridges, ports, vlans):
    interfaces = []
    names = set()
    keys = set()
    for row in rows:
        key = row.get(".id")
        name = exact_name(row.get("name"))
        if not isinstance(key, str) or not _ID.fullmatch(key) or key in keys or name in names:
            raise RouterOsFailure("protocol")
        keys.add(key)
        names.add(name)
        disabled = bool_value(row.get("disabled"))
        running = bool_value(row.get("running"))
        interfaces.append(RouterInterface(
            key, name, text_value(row.get("type")), text_value(row.get("comment"), 512),
            mac_value(row.get("mac-address")),
            "unknown" if disabled is None else "down" if disabled else "up",
            "unknown" if running is None else "up" if running else "down",
        ))
    ethernet_names = tuple(exact_name(row.get("name")) for row in ethernet)
    bridge_rows = tuple(Bridge(exact_name(row.get("name")), bool_value(row.get("vlan-filtering")))
                        for row in bridges)
    bridge_names = {row.name for row in bridge_rows}
    if (len(set(ethernet_names)) != len(ethernet_names)
            or len(bridge_names) != len(bridge_rows)
            or not set(ethernet_names).issubset(names) or not bridge_names.issubset(names)):
        raise RouterOsFailure("protocol")
    port_rows = []
    port_keys = set()
    for row in ports:
        bridge, interface = exact_name(row.get("bridge")), exact_name(row.get("interface"))
        pvid = uint_value(row.get("pvid"), 4094)
        if bridge not in bridge_names or interface not in names or (bridge, interface) in port_keys:
            raise RouterOsFailure("protocol")
        port_keys.add((bridge, interface))
        port_rows.append(BridgePort(bridge, interface, pvid or None,
                                    bool_value(row.get("disabled")), bool_value(row.get("inactive"))))
    vlan_rows = []
    for row in vlans:
        bridge = exact_name(row.get("bridge"))
        if bridge not in bridge_names:
            raise RouterOsFailure("protocol")
        vlan_rows.append(BridgeVlan(
            bridge, vlan_ids(row.get("vlan-ids")),
            members(row.get("tagged")), members(row.get("untagged")),
            members(row.get("current-tagged")), members(row.get("current-untagged")),
        ))
    return InterfaceSnapshot(tuple(interfaces), ethernet_names, bridge_rows,
                             tuple(port_rows), tuple(vlan_rows))


async def collect_interfaces(client: RouterOsClient) -> InterfaceSnapshot:
    rows = [await client.read(resource) for resource in
            ("interfaces", "ethernet", "bridges", "bridge_ports", "bridge_vlans")]
    return normalize_interfaces(*rows)
