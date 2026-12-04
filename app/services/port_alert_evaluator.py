"""Evaluate committed observations without performing network I/O."""
from datetime import datetime, timedelta, timezone
import logging

from sqlalchemy import select, text

from app.database import SessionLocal
from app.models.device import Device
from app.models.interface_sample import InterfaceSample
from app.models.topology import NetworkInterface
from app.models.port_alert import PortAlertRuleRecord
from app.repositories.port_alerts import lock_rule, rule_definition, get_open_incident, apply_decision
from app.services.port_alert_engine import evaluate
from app.services.port_notification_outbox import enqueue

logger = logging.getLogger("infrapulse.port_alerts")
MAX_RULES = 256
MAX_SAMPLES = 512


def evaluate_rule(db, rule_id, *, now):
    row = lock_rule(db, rule_id)
    if row is None or not row.enabled:
        return None
    rule = rule_definition(row)
    port = db.scalar(select(NetworkInterface).join(Device, Device.id == NetworkInterface.device_id)
        .where(Device.device_uid == rule.device_uid,
               NetworkInterface.collector == rule.collector,
               NetworkInterface.interface_key == rule.interface_key)
        .with_for_update(of=(NetworkInterface, Device)))
    if port is None or port.name != rule.expected_name or port.mac_address != rule.expected_mac:
        row.last_outcome = "identity_changed"
        # Require new evidence after a mismatch, even if the old identity returns.
        row.evaluate_after = max(row.evaluate_after, now)
        return None
    # Deliberately evaluate only the latest fresh observation; do not replay
    # historical transitions or emit a burst of old notifications on restart.
    rows = list(db.scalars(select(InterfaceSample).where(
        InterfaceSample.interface_id == port.id,
        InterfaceSample.collected_at >= row.evaluate_after,
        InterfaceSample.collected_at <= now,
    ).order_by(InterfaceSample.collected_at.desc()).limit(MAX_SAMPLES)))
    if not rows:
        return None
    latest = rows[0].collected_at
    if row.cursor_at is not None and latest <= row.cursor_at:
        return None
    if now - latest > timedelta(seconds=rule.max_gap_seconds):
        row.last_outcome = "stale_observations"
        return None
    decision = evaluate(rule, list(reversed(rows)),
                        incident_open=get_open_incident(db, rule_id) is not None,
                        cursor=row.cursor_at)
    incident = apply_decision(db, rule_id, decision, expected_cursor=row.cursor_at)
    if incident is not None:
        enqueue(db, rule, incident, now=now)
    return incident


def evaluate_port_alerts(*, can_dispatch=lambda: True, stop_event=None):
    """Bounded batch; separate transactions prevent a failed rule blocking others."""
    with SessionLocal.begin() as db:
        db.execute(text("SET LOCAL statement_timeout = 3000"))
        ids = list(db.scalars(select(PortAlertRuleRecord.id)
            .where(PortAlertRuleRecord.enabled.is_(True))
            .order_by(PortAlertRuleRecord.id).limit(MAX_RULES + 1)))
    if len(ids) > MAX_RULES:
        logger.warning("Port alert rule limit exceeded; evaluation suspended")
        return 0
    count = 0
    for rule_id in ids:
        if (stop_event is not None and stop_event.is_set()) or not can_dispatch():
            break
        try:
            with SessionLocal.begin() as db:
                db.execute(text("SET LOCAL statement_timeout = 3000"))
                db.execute(text("SET LOCAL lock_timeout = 1000"))
                evaluate_rule(db, rule_id, now=datetime.now(timezone.utc))
            count += 1
        except Exception:
            logger.warning("Port alert rule evaluation failed")
    return count
