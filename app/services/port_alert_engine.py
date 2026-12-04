"""Pure evaluation of ordered, committed observations for one bound rule.

The caller supplies a contiguous suffix ending at the new sample, not a
filtered set of successful readings. The persistence layer owns the cursor
and incident state. No network I/O, logging or database writes here.
"""
from dataclasses import dataclass
from datetime import datetime, timedelta
from math import isfinite
from typing import Literal, Sequence

from app.models.interface_sample import InterfaceSample
from app.services.port_alert_rules import PortAlertRule
from app.services.port_events import detect_transition
from app.services.traffic_rates import calculate_rates


@dataclass(frozen=True)
class AlertDecision:
    action: Literal["open", "resolve", "hold"]
    reason: str
    observed_at: datetime | None = None
    value: float | None = None


def _aware(value):
    return value.tzinfo is not None and value.utcoffset() is not None


def _usable(sample, rule):
    return (sample.interface_id is not None
            and sample.interface_name == rule.expected_name
            and sample.mac_address == rule.expected_mac
            and sample.admin_status == "up"
            and sample.oper_status in ("up", "down"))


def _suffix(samples, rule):
    """Stop at a gap, unknown state, identity change or admin-down."""
    if not samples or not _usable(samples[-1], rule):
        return []
    result = [samples[-1]]
    for sample in reversed(samples[:-1]):
        newer = result[-1]
        gap = (newer.collected_at - sample.collected_at).total_seconds()
        if (not _usable(sample, rule) or sample.interface_id != newer.interface_id
                or not 0 < gap <= rule.max_gap_seconds):
            break
        result.append(sample)
    return list(reversed(result))


def _rates(previous, current, rule):
    rates = calculate_rates(previous, current, max_gap_seconds=rule.max_gap_seconds)
    if rates.quality != "continuous" and not (
            rule.allow_estimated and rates.quality == "estimated"):
        return None
    if rule.kind == "utilization":
        values = (rates.rx_utilization_percent, rates.tx_utilization_percent)
        maximum = 100
    elif rule.kind == "errors":
        values = (rates.rx_errors_per_second, rates.tx_errors_per_second)
        maximum = float("inf")
    else:
        values = (rates.rx_discards_per_second, rates.tx_discards_per_second)
        maximum = float("inf")
    if any(v is not None and (not isfinite(v) or not 0 <= v <= maximum)
           for v in values):
        return None
    available = [v for v in values if v is not None]
    return (max(available), len(available) == 2) if available else None


def evaluate(rule: PortAlertRule, samples: Sequence[InterfaceSample], *,
             incident_open: bool, cursor: datetime | None = None) -> AlertDecision:
    """Evaluate only new evidence; caller must also verify inventory UUID/key."""
    if not rule.enabled:
        return AlertDecision("hold", "disabled")
    if not samples:
        return AlertDecision("hold", "no_observations")
    if any(not _aware(s.collected_at) for s in samples) or (
            cursor is not None and not _aware(cursor)):
        return AlertDecision("hold", "invalid_timestamp")
    if any(a.collected_at >= b.collected_at for a, b in zip(samples, samples[1:])):
        return AlertDecision("hold", "unordered_observations")
    latest = samples[-1].collected_at
    if cursor is not None and latest <= cursor:
        return AlertDecision("hold", "already_evaluated", latest)
    rows = _suffix(samples, rule)
    if not rows:
        return AlertDecision("hold", "unknown_or_changed", latest)

    def hold(reason="insufficient_evidence"):
        return AlertDecision("hold", reason, latest)

    n = rule.streak_length
    if rule.kind == "link_down":
        if incident_open:
            if len(rows) >= n and all(s.oper_status == "up" for s in rows[-n:]):
                return AlertDecision("resolve", "link_recovered", latest)
        elif len(rows) >= n + 1 and rows[-n-1].oper_status == "up" and all(
                s.oper_status == "down" for s in rows[-n:]):
            return AlertDecision("open", "observed_link_down", latest)
        return hold()

    if rule.kind == "flapping":
        cutoff = latest - timedelta(seconds=rule.flap_window_seconds)
        events = [detect_transition(a, b, max_gap_seconds=rule.max_gap_seconds)
                  for a, b in zip(rows, rows[1:])]
        count = sum(e is not None and cutoff < e.observed_at <= latest for e in events)
        if not incident_open and count >= rule.flap_threshold:
            return AlertDecision("open", "observed_flapping", latest, float(count))
        # A full fresh observation window is necessary for recovery.
        if (incident_open and rows[0].collected_at <= cutoff
                and count < rule.flap_threshold
                and rows[-1].oper_status == "up"):
            return AlertDecision("resolve", "flapping_subsided", latest, float(count))
        return hold()

    if len(rows) < n + 1:
        return hold()
    tail = rows[-(n+1):]
    values = [_rates(a, b, rule) for a, b in zip(tail, tail[1:])]
    if any(v is None for v in values):
        return hold("invalid_rate_evidence")
    if not incident_open and all(v[0] >= rule.high for v in values):
        return AlertDecision("open", "threshold_exceeded", latest, values[-1][0])
    if incident_open and all(v[1] and v[0] < rule.low for v in values):
        return AlertDecision("resolve", "below_recovery_threshold", latest, values[-1][0])
    return hold()
