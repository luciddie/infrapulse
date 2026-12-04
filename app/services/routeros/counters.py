"""Normalize optional RouterOS interface statistics without floating point conversion."""
import re
from dataclasses import dataclass

from app.services.routeros.client import RouterOsFailure


@dataclass(frozen=True)
class RouterCounters:
    interface_key: str
    rx_bytes: int | None
    tx_bytes: int | None
    rx_errors: int | None
    tx_errors: int | None
    rx_discards: int | None
    tx_discards: int | None


def counter_value(value: object) -> int | None:
    if type(value) is int:
        number = value
    elif isinstance(value, str) and re.fullmatch(r"[0-9]{1,20}", value):
        number = int(value)
    else:
        return None
    return number if 0 <= number <= 2**64 - 1 else None


def normalize_counters(rows, interfaces) -> tuple[RouterCounters, ...]:
    known = {row.interface_key: row.name for row in interfaces}
    seen = set()
    result = []
    for row in rows:
        key = row.get(".id")
        if not isinstance(key, str) or key in seen or key not in known or row.get("name") != known[key]:
            raise RouterOsFailure("protocol")
        seen.add(key)
        result.append(RouterCounters(key, *(counter_value(row.get(field)) for field in
            ("rx-byte", "tx-byte", "rx-error", "tx-error", "rx-drop", "tx-drop"))))
    if seen != set(known):
        raise RouterOsFailure("protocol")
    return tuple(result)
