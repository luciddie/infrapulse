from datetime import datetime, timedelta, timezone
from decimal import Decimal

import pytest

from app.models.interface_sample import InterfaceSample
from app.services.traffic_rates import calculate_rates


def sample(seconds=0, **changes):
    values = dict(
        interface_id=1,
        collected_at=datetime(2026, 12, 4, tzinfo=timezone.utc) + timedelta(seconds=seconds),
        interface_name="ether1", mac_address="00:11:22:33:44:55",
        admin_status="up", oper_status="up", speed_bps=1_000_000_000,
        uptime_ticks=100_000 + seconds * 100, counter_discontinuity=0,
        rx_bytes=Decimal(2**63 + seconds * 12_500_000),
        tx_bytes=Decimal(2**63 + seconds * 6_250_000),
        rx_errors=seconds, tx_errors=0, rx_discards=0, tx_discards=0,
    )
    values.update(changes)
    return InterfaceSample(**values)


def test_exact_large_counter_deltas():
    rates = calculate_rates(sample(), sample(10))
    assert rates.quality == "continuous"
    assert rates.rx_bps == 100_000_000
    assert rates.tx_bps == 50_000_000
    assert rates.rx_utilization_percent == pytest.approx(10)
    assert rates.tx_utilization_percent == pytest.approx(5)
    assert rates.rx_errors_per_second == 1


@pytest.mark.parametrize(("changes", "quality"), [
    ({"uptime_ticks": 1}, "uptime_discontinuity"),
    ({"counter_discontinuity": 100}, "counter_discontinuity"),
    ({"interface_name": "ether2"}, "identity_changed"),
    ({"interface_id": 2}, "identity_changed"),
    ({"oper_status": "down"}, "port_not_up"),
    ({"uptime_ticks": None}, "missing_uptime"),
])
def test_invalid_continuity(changes, quality):
    rates = calculate_rates(sample(), sample(10, **changes))
    assert rates.quality == quality
    assert rates.rx_bps is None
    assert rates.tx_bps is None


def test_missing_and_decreasing_counters():
    rates = calculate_rates(sample(), sample(10, rx_bytes=1, tx_bytes=None))
    assert rates.rx_bps is None and rates.tx_bps is None
    assert rates.quality == "estimated"
    assert rates.rx_errors_per_second == 1


def test_routeros_estimate_without_discontinuity_marker():
    rates = calculate_rates(sample(counter_discontinuity=None),
                            sample(10, counter_discontinuity=None, speed_bps=None))
    assert rates.quality == "estimated"
    assert rates.rx_bps == 100_000_000
    assert rates.rx_utilization_percent is None


def test_gap_and_reversed_timestamps():
    assert calculate_rates(sample(), sample(901)).quality == "gap"
    assert calculate_rates(sample(10), sample()).quality == "invalid_interval"


def test_invalid_gap_policy():
    with pytest.raises(ValueError):
        calculate_rates(sample(), sample(10), max_gap_seconds=0)
