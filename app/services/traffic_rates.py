"""Conservative interval estimates from two historical interface samples."""
from dataclasses import dataclass
from decimal import Decimal

from app.models.interface_sample import InterfaceSample


@dataclass(frozen=True)
class TrafficRates:
    interval_seconds: float | None = None
    quality: str = "unknown"
    rx_bps: float | None = None
    tx_bps: float | None = None
    rx_utilization_percent: float | None = None
    tx_utilization_percent: float | None = None
    rx_errors_per_second: float | None = None
    tx_errors_per_second: float | None = None
    rx_discards_per_second: float | None = None
    tx_discards_per_second: float | None = None


def _delta(old, new, maximum: int) -> int | None:
    if old is None or new is None:
        return None
    if not isinstance(old, (int, Decimal)) or not isinstance(new, (int, Decimal)):
        return None
    if isinstance(old, bool) or isinstance(new, bool):
        return None
    if not 0 <= old <= new <= maximum or int(old) != old or int(new) != new:
        return None
    return int(new) - int(old)


def calculate_rates(previous: InterfaceSample, current: InterfaceSample, *,
                    max_gap_seconds: int = 900) -> TrafficRates:
    """Never infer a rate across a detected reset, port change or long gap.

    Missing discontinuity markers (e.g. RouterOS) permit only estimates.
    Counter wrap and reset cannot always be distinguished, so a decrease
    yields no rate for that counter rather than an invented wrap correction.
    """
    if type(max_gap_seconds) is not int or not 1 <= max_gap_seconds <= 86400:
        raise ValueError("Invalid maximum sample gap")
    for value in (previous.collected_at, current.collected_at):
        if value.tzinfo is None or value.utcoffset() is None:
            return TrafficRates(quality="invalid_timestamp")
    elapsed = (current.collected_at - previous.collected_at).total_seconds()
    if elapsed <= 0:
        return TrafficRates(quality="invalid_interval")
    if elapsed > max_gap_seconds:
        return TrafficRates(elapsed, "gap")
    if (previous.interface_id is None or previous.interface_id != current.interface_id
            or previous.interface_name != current.interface_name
            or previous.mac_address != current.mac_address):
        return TrafficRates(elapsed, "identity_changed")
    if previous.uptime_ticks is None or current.uptime_ticks is None:
        return TrafficRates(elapsed, "missing_uptime")
    uptime_delta = current.uptime_ticks - previous.uptime_ticks
    # sysUpTime is centiseconds; allow modest transport and sampling skew.
    # A wrap, reboot, or implausible elapsed uptime is not a continuous interval.
    if uptime_delta < 0 or abs(uptime_delta / 100 - elapsed) > max(5, elapsed * 0.1):
        return TrafficRates(elapsed, "uptime_discontinuity")
    before, after = previous.counter_discontinuity, current.counter_discontinuity
    if before != after:
        return TrafficRates(elapsed, "counter_discontinuity")
    if previous.oper_status != "up" or current.oper_status != "up":
        return TrafficRates(elapsed, "port_not_up")

    def rate(field: str, multiplier: int = 1) -> float | None:
        delta = _delta(getattr(previous, field), getattr(current, field), 2**64 - 1)
        return None if delta is None else delta * multiplier / elapsed

    rx, tx = rate("rx_bytes", 8), rate("tx_bytes", 8)
    speed = current.speed_bps
    stable_speed = speed is not None and speed > 0 and speed == previous.speed_bps

    def utilization(value: float | None) -> float | None:
        if value is None or not stable_speed:
            return None
        return value / speed * 100

    values = (rx, tx, rate("rx_errors"), rate("tx_errors"),
              rate("rx_discards"), rate("tx_discards"))
    quality = ("unavailable" if all(value is None for value in values)
               else "estimated" if before is None or any(value is None for value in values)
               else "continuous")
    return TrafficRates(elapsed, quality, rx, tx, utilization(rx), utilization(tx),
                        *values[2:])
