"""Normalize IF-MIB values without inventing missing observations."""
from dataclasses import dataclass
from typing import Mapping


ADMIN_STATUS = {1: "up", 2: "down", 3: "testing"}
OPER_STATUS = {
    1: "up", 2: "down", 3: "testing", 4: "unknown",
    5: "dormant", 6: "not_present", 7: "lower_layer_down",
}


@dataclass(frozen=True)
class InterfaceObservation:
    interface_key: str
    name: str
    description: str | None
    mac_address: str | None
    admin_status: str
    oper_status: str
    speed_bps: int | None


def _text(value: object, limit: int) -> str | None:
    if isinstance(value, bytes):
        value = value.decode("utf-8", errors="replace")
    if not isinstance(value, str):
        return None
    value = "".join(ch for ch in value if ch.isprintable()).strip()
    return value[:limit] or None


def _number(value: object, maximum: int) -> int | None:
    if type(value) is int and 0 <= value <= maximum:
        return value
    return None


def _mac(value: object) -> str | None:
    if not isinstance(value, bytes) or len(value) != 6:
        return None
    if value == bytes(6) or value[0] & 1:
        return None
    return ":".join(f"{part:02X}" for part in value)


def normalize_interfaces(
    columns: Mapping[str, Mapping[int, object]],
    *, max_interfaces: int = 512,
) -> list[InterfaceObservation]:
    """Join sparse columns by ifIndex; never infer operational state."""
    if not 1 <= max_interfaces <= 4096:
        raise ValueError("Invalid interface limit")
    indexes: set[int] = set()
    for column in columns.values():
        for index in column:
            if type(index) is not int or not 1 <= index <= 2147483647:
                raise ValueError("Invalid ifIndex")
            indexes.add(index)
            if len(indexes) > max_interfaces:
                raise ValueError("Interface limit exceeded")

    def get(column: str, index: int):
        return columns.get(column, {}).get(index)

    observations = []
    for index in sorted(indexes):
        name = (_text(get("ifName", index), 255)
                or _text(get("ifDescr", index), 255)
                or f"ifIndex-{index}")
        description = (_text(get("ifAlias", index), 512)
                       or _text(get("ifDescr", index), 512))
        speed = _number(get("ifSpeed", index), 4294967295)
        high = _number(get("ifHighSpeed", index), 4294967295)
        # ifSpeed saturates at Gauge32 max. ifHighSpeed is in Mbit/s.
        if speed is None or speed == 4294967295:
            speed = high * 1_000_000 if high else None
        elif speed == 0:
            speed = high * 1_000_000 if high else None
        admin = _number(get("ifAdminStatus", index), 3)
        oper = _number(get("ifOperStatus", index), 7)
        observations.append(InterfaceObservation(
            interface_key=str(index), name=name, description=description,
            mac_address=_mac(get("ifPhysAddress", index)),
            admin_status=ADMIN_STATUS.get(admin, "unknown"),
            oper_status=OPER_STATUS.get(oper, "unknown"),
            speed_bps=speed,
        ))
    return observations
