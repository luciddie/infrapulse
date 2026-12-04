"""Optional IF-MIB counters keyed by verified interface index."""
from dataclasses import dataclass
from typing import Mapping

from app.services.snmp.normalizer import _number

COUNTER_COLUMNS = {
    "rx_bytes": ("ifHCInOctets", 2**64 - 1),
    "tx_bytes": ("ifHCOutOctets", 2**64 - 1),
    "rx_errors": ("ifInErrors", 2**32 - 1),
    "tx_errors": ("ifOutErrors", 2**32 - 1),
    "rx_discards": ("ifInDiscards", 2**32 - 1),
    "tx_discards": ("ifOutDiscards", 2**32 - 1),
    "counter_discontinuity": ("ifCounterDiscontinuityTime", 2**32 - 1),
}


@dataclass(frozen=True)
class InterfaceCounters:
    interface_key: str
    rx_bytes: int | None = None
    tx_bytes: int | None = None
    rx_errors: int | None = None
    tx_errors: int | None = None
    rx_discards: int | None = None
    tx_discards: int | None = None
    counter_discontinuity: int | None = None


def normalize_counters(index: int, columns: Mapping[str, Mapping[int, object]]) -> InterfaceCounters:
    return InterfaceCounters(str(index), **{
        field: _number(columns.get(oid, {}).get(index), maximum)
        for field, (oid, maximum) in COUNTER_COLUMNS.items()
    })
