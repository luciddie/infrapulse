from datetime import datetime, timedelta, timezone

import pytest

from app.models.interface_sample import InterfaceSample
from app.services.port_events import detect_transition, port_events, flap_count


def sample(seconds, status="up", **changes):
    values = dict(interface_id=1, interface_name="ether1", mac_address=None,
                  collected_at=datetime(2026, 12, 4, tzinfo=timezone.utc) + timedelta(seconds=seconds),
                  admin_status="up", oper_status=status)
    values.update(changes)
    return InterfaceSample(**values)


def test_observed_transitions_and_window():
    rows = [sample(0), sample(60, "down"), sample(120), sample(180, "down"), sample(240)]
    events = port_events(rows[::-1])
    assert [event.event_type for event in events] == ["link_down", "link_up", "link_down", "link_up"]
    assert flap_count(events, interface_id=1, as_of=rows[-1].collected_at) == 4
    assert flap_count(events, interface_id=1, as_of=rows[-1].collected_at, window_seconds=120) == 2
    assert flap_count(events, interface_id=2, as_of=rows[-1].collected_at) == 0


@pytest.mark.parametrize("changes", [
    {"admin_status": "down"}, {"interface_id": 2}, {"interface_name": "ether2"},
    {"mac_address": "00:11:22:33:44:55"}, {"oper_status": "unknown"},
])
def test_invalid_transition(changes):
    assert detect_transition(sample(0), sample(60, "down", **changes)) is None


def test_gaps_duplicates_and_unknown_states():
    assert detect_transition(sample(0), sample(901, "down")) is None
    assert detect_transition(sample(0), sample(0, "down")) is None
    assert port_events([sample(0), sample(60, "unknown"), sample(120, "down")]) == []
