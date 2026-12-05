"""Fresh configuration changes only; delivery is at least once, not exactly once."""
import logging
from dataclasses import dataclass, field
from datetime import datetime, timedelta, timezone
from uuid import UUID, uuid4

from sqlalchemy import and_, or_, select, text
from sqlalchemy.dialects.postgresql import insert

from app.config import settings
from app.database import SessionLocal
from app.models.configuration_diff import ConfigurationDiffRecord as Record
from app.models.configuration_diff import ConfigurationDriftNotification as Notification
from app.models.configuration_backup import ConfigurationArchive as Archive
from app.services.maintenance_policy import decide
from app.services.routeros.configuration_snapshot import RESOURCE_NAMES
from app.services.telegram import send_message

logger = logging.getLogger("infrapulse.drift_notifications")
MAX_AGE = timedelta(hours=1)
FRESH_CAPTURE = timedelta(minutes=5)
MAX_ATTEMPTS = 5
LEASE = timedelta(seconds=120)
RETRY_SECONDS = (30, 120, 300, 900)


def enabled():
    return bool(settings.configuration_drift_enabled
                and settings.configuration_drift_notifications_enabled
                and settings.telegram_enabled and settings.telegram_bot_token
                and settings.telegram_chat_id)


def enqueue(db, values, *, captured_at, now, enabled_since):
    # No historical replay, including archives captured before this process
    # enabled notification delivery. Restart deliberately resets this boundary.
    if (not enabled() or enabled_since is None or values["status"] != "changed"
            or not enabled_since <= captured_at <= now
            or now - captured_at > FRESH_CAPTURE):
        return
    status = "pending"
    if settings.maintenance_enabled:
        try:
            with db.begin_nested():
                # Resolve trusted archive metadata, not caller-provided identity or plaintext.
                context = db.execute(select(Archive.device_uid, Archive.finished_at)
                    .where(Archive.archive_uid == values["current_archive_uid"])).one()
                if decide(db, device_uid=context.device_uid, event_kind="configuration_drift",
                          event_ref=str(values["current_archive_uid"]),
                          event_at=context.finished_at, now=now).suppressed:
                    status = "suppressed"
        except Exception:
            logger.warning("Configuration drift maintenance policy unavailable")
            status = "failed"
    db.execute(insert(Notification).values(
        current_archive_uid=values["current_archive_uid"], status=status,
        attempts=0, created_at=now, next_attempt_at=now,
    ).on_conflict_do_nothing(index_elements=[Notification.current_archive_uid]))


@dataclass(frozen=True)
class Delivery:
    archive_uid: UUID
    token: UUID
    message: str = field(repr=False)


def claim_one(db, *, now):
    due = or_(and_(Notification.status == "pending", Notification.next_attempt_at <= now),
              and_(Notification.status == "sending", Notification.lease_until <= now))
    row = db.scalar(select(Notification).where(due)
        .order_by(Notification.next_attempt_at, Notification.current_archive_uid)
        .limit(1).with_for_update(skip_locked=True))
    if row is None:
        return None
    if now - row.created_at >= MAX_AGE or row.attempts >= MAX_ATTEMPTS:
        row.status = "expired" if now - row.created_at >= MAX_AGE else "failed"
        row.lease_token = row.lease_until = None
        return None
    record = db.get(Record, row.current_archive_uid)
    if record is None or record.status != "changed":
        row.status = "failed"
        row.lease_token = row.lease_until = None
        return None
    totals = {kind: sum(getattr(record, resource + "_" + kind) for resource in RESOURCE_NAMES)
              for kind in ("added", "removed", "modified")}
    # Deliberately omit device identifiers, names, addresses and configuration values.
    message = ("InfraPulse: configuration change detected\n"
               f"Added: {totals['added']} | Removed: {totals['removed']} | Modified: {totals['modified']}\n"
               "Review Configuration Changes in Obsidian.")
    row.status = "sending"
    row.attempts += 1
    row.lease_token = uuid4()
    row.lease_until = now + LEASE
    db.flush()
    return Delivery(row.current_archive_uid, row.lease_token, message)


def authorize_delivery(db, delivery, *, now):
    """Check lease and archive capture metadata immediately before HTTP."""
    row = db.scalar(select(Notification).where(
        Notification.current_archive_uid == delivery.archive_uid).with_for_update())
    if (row is None or row.status != "sending" or row.lease_token != delivery.token
            or row.lease_until is None or row.lease_until <= now):
        return False
    if not settings.maintenance_enabled:
        return True
    try:
        with db.begin_nested():
            context = db.execute(select(Record.device_uid, Archive.finished_at)
                .join(Archive, Archive.archive_uid == Record.current_archive_uid)
                .where(Record.current_archive_uid == row.current_archive_uid,
                       Record.status == "changed", Archive.device_uid == Record.device_uid)).one()
            decision = decide(db, device_uid=context.device_uid,
                              event_kind="configuration_drift",
                              event_ref=str(row.current_archive_uid),
                              event_at=context.finished_at, now=now)
        if not decision.suppressed:
            return True
        row.status = "suppressed"
    except Exception:
        logger.warning("Configuration drift delivery maintenance policy unavailable")
        row.status = "failed"
    row.lease_token = row.lease_until = None
    row.sent_at = None
    db.flush()
    return False


def acknowledge(db, delivery, *, success, now):
    row = db.scalar(select(Notification).where(
        Notification.current_archive_uid == delivery.archive_uid).with_for_update())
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
    """At most one delivery per invocation; release DB transaction before HTTP."""
    def permitted():
        return enabled() and (stop_event is None or not stop_event.is_set()) and can_dispatch()
    if not permitted():
        return 0
    with SessionLocal.begin() as db:
        db.execute(text("SET LOCAL statement_timeout = 3000"))
        db.execute(text("SET LOCAL lock_timeout = 1000"))
        delivery = claim_one(db, now=datetime.now(timezone.utc))
    if delivery is None or not permitted():
        return 0
    if settings.maintenance_enabled:
        with SessionLocal.begin() as db:
            db.execute(text("SET LOCAL statement_timeout = 3000"))
            db.execute(text("SET LOCAL lock_timeout = 1000"))
            allowed = authorize_delivery(db, delivery, now=datetime.now(timezone.utc))
        if not allowed:
            return 0
    if not permitted():
        return 0
    try:
        success = bool(sender(delivery.message))
    except Exception:
        success = False
    with SessionLocal.begin() as db:
        db.execute(text("SET LOCAL statement_timeout = 3000"))
        db.execute(text("SET LOCAL lock_timeout = 1000"))
        acknowledge(db, delivery, success=success, now=datetime.now(timezone.utc))
    return 1
