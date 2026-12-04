"""Derive observed port transitions from ordered historical samples."""
from dataclasses import dataclass
from datetime import datetime, timedelta

from app.models.interface_sample import InterfaceSample


@dataclass(frozen=True)
class PortEvent:
    interface_id: int
    observed_at: datetime
    previous_status: str
    current_status: str
    event_type: str


def detect_transition(previous: InterfaceSample, current: InterfaceSample, *,
                      max_gap_seconds: int = 900) -> PortEvent | None:
    if type(max_gap_seconds) is not int or not 1 <= max_gap_seconds <= 86400:
        raise ValueError("Invalid maximum observation gap")
    if any(t.tzinfo is None or t.utcoffset() is None
           for t in (previous.collected_at, current.collected_at)):
        return None
    gap = (current.collected_at - previous.collected_at).total_seconds()
    if not 0 < gap <= max_gap_seconds:
        return None
    if (previous.interface_id is None or previous.interface_id != current.interface_id
            or previous.interface_name != current.interface_name
            or previous.mac_address != current.mac_address):
        return None
    if (previous.admin_status != "up" or current.admin_status != "up"
            or previous.oper_status not in ("up", "down")
            or current.oper_status not in ("up", "down")
            or previous.oper_status == current.oper_status):
        return None
    return PortEvent(current.interface_id, current.collected_at,
                     previous.oper_status, current.oper_status,
                     "link_up" if current.oper_status == "up" else "link_down")


def port_events(samples: list[InterfaceSample], *, max_gap_seconds: int = 900) -> list[PortEvent]:
    """Only adjacent samples count; unknown states interrupt continuity."""
    ordered = sorted(samples, key=lambda row: row.collected_at)
    events = []
    for previous, current in zip(ordered, ordered[1:]):
        event = detect_transition(previous, current, max_gap_seconds=max_gap_seconds)
        if event is not None:
            events.append(event)
    return events


def flap_count(events: list[PortEvent], *, interface_id: int, as_of: datetime,
               window_seconds: int = 600) -> int:
    """Count observed transitions, not inferred outages or actual flap cycles."""
    if type(window_seconds) is not int or not 1 <= window_seconds <= 86400:
        raise ValueError("Invalid flap window")
    if as_of.tzinfo is None or as_of.utcoffset() is None:
        raise ValueError("Timestamp must be timezone-aware")
    cutoff = as_of - timedelta(seconds=window_seconds)
    return len({event.observed_at for event in events
                if event.interface_id == interface_id and cutoff < event.observed_at <= as_of})
