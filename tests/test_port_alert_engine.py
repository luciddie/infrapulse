from datetime import datetime, timedelta, timezone

import pytest

from app.models.interface_sample import InterfaceSample
from app.services.port_alert_rules import PortAlertRule
from app.services.port_alert_engine import evaluate

START = datetime(2026, 1, 1, tzinfo=timezone.utc)
MAC = "00:11:22:33:44:55"


def rule(kind="link_down", **kwargs):
    return PortAlertRule(**({
        "device_uid": "12345678-1234-4234-8234-123456789abc",
        "collector": "snmp", "interface_key": "1",
        "expected_name": "ether1", "expected_mac": MAC,
        "kind": kind, "enabled": True,
    } | kwargs))


def sample(i, status="up", **kwargs):
    return InterfaceSample(**({
        "interface_id": 1, "collected_at": START + timedelta(seconds=i*60),
        "interface_name": "ether1", "mac_address": MAC,
        "admin_status": "up", "oper_status": status,
        "speed_bps": 800, "uptime_ticks": 10000+i*6000,
        "counter_discontinuity": 0, "rx_bytes": i*5400, "tx_bytes": i*5400,
        "rx_errors": i*60, "tx_errors": i*60,
        "rx_discards": i*60, "tx_discards": i*60,
    } | kwargs))


def test_link_open_and_recovery():
    rows = [sample(0), sample(1, "down"), sample(2, "down")]
    assert evaluate(rule(), rows[:2], incident_open=False).action == "hold"
    assert evaluate(rule(), rows, incident_open=False).action == "open"
    assert evaluate(rule(), rows, incident_open=True).action == "hold"
    rows += [sample(3), sample(4)]
    assert evaluate(rule(), rows, incident_open=True).action == "resolve"


@pytest.mark.parametrize("middle", [
    {"admin_status": "down"}, {"oper_status": "unknown"},
    {"mac_address": "00:11:22:33:44:66"}, {"interface_id": 2},
])
def test_invalid_observation_breaks_link_streak(middle):
    rows = [sample(0), sample(1, "down", **middle), sample(2, "down")]
    assert evaluate(rule(), rows, incident_open=False).action == "hold"


def test_gap_initial_down_and_cursor():
    rows = [sample(0), sample(20, "down"), sample(21, "down")]
    assert evaluate(rule(), rows, incident_open=False).action == "hold"
    assert evaluate(rule(), rows[1:], incident_open=False).action == "hold"
    assert evaluate(rule(), rows, incident_open=False, cursor=rows[-1].collected_at).reason == "already_evaluated"
    assert evaluate(rule(), list(reversed(rows)), incident_open=False).reason == "unordered_observations"


def test_flapping_recovery_requires_full_window():
    rows = [sample(i, "up" if i % 2 == 0 else "down") for i in range(5)]
    r = rule("flapping")
    assert evaluate(r, rows, incident_open=False).action == "open"
    assert evaluate(r, rows, incident_open=True).action == "hold"
    rows += [sample(i) for i in range(5, 16)]
    assert evaluate(r, rows, incident_open=True).action == "resolve"


def test_utilization_hysteresis():
    r = rule("utilization")
    rows = [sample(i) for i in range(4)]
    assert evaluate(r, rows, incident_open=False).action == "open"
    rows += [sample(i, rx_bytes=16200+(i-3)*3000,
                    tx_bytes=16200+(i-3)*3000) for i in range(4,7)]
    assert evaluate(r, rows, incident_open=True).action == "resolve"


def test_missing_direction_requires_opt_in_and_cannot_recover():
    rows = [sample(i, tx_bytes=None) for i in range(4)]
    assert evaluate(rule("utilization"), rows, incident_open=False).action == "hold"
    r = rule("utilization", allow_estimated=True)
    assert evaluate(r, rows, incident_open=False).action == "open"
    low = [sample(i, rx_bytes=i*3000, tx_bytes=None) for i in range(4)]
    assert evaluate(r, low, incident_open=True).action == "hold"


def test_counter_reset_and_impossible_utilization():
    r = rule("utilization", allow_estimated=True)
    rows = [sample(i, rx_bytes=i*9000) for i in range(4)]
    assert evaluate(r, rows, incident_open=False).action == "hold"
    rows = [sample(i) for i in range(3)] + [sample(3, counter_discontinuity=1)]
    assert evaluate(r, rows, incident_open=False).action == "hold"


@pytest.mark.parametrize("kind", ["errors", "discards"])
def test_explicit_rate_thresholds(kind):
    with pytest.raises(ValueError):
        rule(kind)
    r = rule(kind, open_threshold=1, recovery_threshold=0.5)
    assert evaluate(r, [sample(i) for i in range(4)], incident_open=False).action == "open"


def test_disabled_and_unknown_evidence():
    assert evaluate(rule(enabled=False), [sample(0)], incident_open=False).reason == "disabled"
    assert evaluate(rule(), [], incident_open=True).action == "hold"
    assert evaluate(rule(), [sample(0, "unknown")], incident_open=True).action == "hold"
