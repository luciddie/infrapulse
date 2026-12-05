"""Bounded, opt-in Telegram delivery with durable leases.

A crash after Telegram accepts a message but before acknowledgement can
produce a duplicate. The lease token fences database acknowledgement only.
"""
from dataclasses import dataclass, field
from datetime import datetime, timedelta, timezone
import logging
from uuid import UUID, uuid4

from sqlalchemy import and_, or_, select, text
from sqlalchemy.dialects.postgresql import insert

from app.config import settings
from app.database import SessionLocal
from app.models.port_alert import PortNotification, PortIncident, PortAlertRuleRecord
from app.services.maintenance_policy import decide
from app.services.telegram import send_message

logger = logging.getLogger("infrapulse.port_notifications")
MAX_ATTEMPTS = 5
LEASE_SECONDS = 120
MAX_AGE = timedelta(hours=1)
RETRY_SECONDS = (30, 120, 300, 900)


def delivery_enabled():
    return bool(settings.port_alerts_enabled and settings.port_alert_notifications_enabled
                and settings.telegram_enabled and settings.telegram_bot_token
                and settings.telegram_chat_id)


def enqueue(db, rule, incident, *, now):
    if not delivery_enabled():
        return
    event = incident.status
    observed = incident.started_at if event == "open" else incident.resolved_at
    if observed is None or now - observed >= MAX_AGE:
        return
    # A failed policy lookup must not roll back the committed incident transition.
    # A savepoint isolates suppression audit failures; drop the alert terminally.
    status = "pending"
    if settings.maintenance_enabled:
        try:
            with db.begin_nested():
                if decide(db, device_uid=rule.device_uid, event_kind="port_" + event,
                          event_ref=str(incident.id), event_at=observed, now=now).suppressed:
                    status = "suppressed"
        except Exception:
            logger.warning("Port notification maintenance policy unavailable")
            status = "failed"
    name = "".join(c if c.isprintable() else " " for c in rule.expected_name)
    reason = incident.reason if event == "open" else incident.recovery_reason
    message = (f"InfraPulse port incident #{incident.id}: {event.upper()}\n"
               f"Device: {rule.device_uid}\nInterface: {name}\n"
               f"Rule: {rule.kind}\nReason: {reason}\nObserved: {observed.isoformat()}")
    db.execute(insert(PortNotification).values(
        incident_id=incident.id, event=event, message=message[:1024],
        status=status, attempts=0, created_at=now, next_attempt_at=now,
    ).on_conflict_do_nothing(constraint="uq_port_notification_event"))


@dataclass(frozen=True)
class Delivery:
    id: int
    token: UUID
    message: str = field(repr=False)


def claim_one(db, *, now):
    due = or_(
        and_(PortNotification.status == "pending", PortNotification.next_attempt_at <= now),
        and_(PortNotification.status == "sending", PortNotification.lease_until <= now),
    )
    row = db.scalar(select(PortNotification).where(due)
                    .order_by(PortNotification.next_attempt_at, PortNotification.id)
                    .limit(1).with_for_update(skip_locked=True))
    if row is None:
        return None
    if now - row.created_at >= MAX_AGE or row.attempts >= MAX_ATTEMPTS:
        row.status = "expired" if now - row.created_at >= MAX_AGE else "failed"
        row.lease_token = row.lease_until = None
        return None
    row.attempts += 1
    row.status = "sending"
    row.lease_token = uuid4()
    row.lease_until = now + timedelta(seconds=LEASE_SECONDS)
    db.flush()
    return Delivery(row.id, row.lease_token, row.message)


def authorize_delivery(db, delivery, *, now):
    """Check current lease and typed event context immediately before HTTP."""
    row = db.scalar(select(PortNotification).where(
        PortNotification.id == delivery.id).with_for_update())
    if (row is None or row.status != "sending" or row.lease_token != delivery.token
            or row.lease_until is None or row.lease_until <= now):
        return False
    if not settings.maintenance_enabled:
        return True
    try:
        with db.begin_nested():
            context = db.execute(select(PortIncident, PortAlertRuleRecord)
                .join(PortAlertRuleRecord, PortIncident.rule_id == PortAlertRuleRecord.id)
                .where(PortIncident.id == row.incident_id)).one()
            incident, rule = context
            observed = incident.started_at if row.event == "open" else incident.resolved_at
            decision = decide(db, device_uid=rule.device_uid, event_kind="port_" + row.event,
                              event_ref=str(incident.id), event_at=observed, now=now)
        if not decision.suppressed:
            return True
        row.status = "suppressed"
    except Exception:
        logger.warning("Port delivery maintenance policy unavailable")
        row.status = "failed"
    row.lease_token = row.lease_until = None
    row.sent_at = None
    db.flush()
    return False


def acknowledge(db, delivery, *, success, now):
    row = db.scalar(select(PortNotification).where(
        PortNotification.id == delivery.id).with_for_update())
    if row is None or row.status != "sending" or row.lease_token != delivery.token:
        return False
    row.lease_token = row.lease_until = None
    if success:
        row.status = "sent"
        row.sent_at = now
    elif now - row.created_at >= MAX_AGE:
        row.status = "expired"
    elif row.attempts >= MAX_ATTEMPTS:
        row.status = "failed"
    else:
        row.status = "pending"
        row.next_attempt_at = now + timedelta(seconds=RETRY_SECONDS[row.attempts - 1])
    return True


def deliver_pending(*, can_dispatch=lambda: True, stop_event=None, sender=send_message):
    """At most four sends per cycle; no open DB transaction during HTTP."""
    count = 0
    for _ in range(4):
        if not delivery_enabled() or (stop_event is not None and stop_event.is_set()) or not can_dispatch():
            break
        with SessionLocal.begin() as db:
            db.execute(text("SET LOCAL statement_timeout = 3000"))
            delivery = claim_one(db, now=datetime.now(timezone.utc))
        if delivery is None:
            break
        if not delivery_enabled() or (stop_event is not None and stop_event.is_set()) or not can_dispatch():
            # Leave the lease to expire. Never send after losing dispatch permission.
            break
        # No DB transaction remains open during the external request.
        if settings.maintenance_enabled:
            with SessionLocal.begin() as db:
                db.execute(text("SET LOCAL statement_timeout = 3000"))
                db.execute(text("SET LOCAL lock_timeout = 1000"))
                allowed = authorize_delivery(db, delivery, now=datetime.now(timezone.utc))
            if not allowed:
                continue
        if not delivery_enabled() or (stop_event is not None and stop_event.is_set()) or not can_dispatch():
            break
        try:
            success = bool(sender(delivery.message))
        except Exception:
            success = False
        with SessionLocal.begin() as db:
            db.execute(text("SET LOCAL statement_timeout = 3000"))
            acknowledge(db, delivery, success=success, now=datetime.now(timezone.utc))
        count += 1
    return count
