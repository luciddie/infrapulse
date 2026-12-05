"""Typed notification suppression policy; no network I/O."""
from dataclasses import dataclass
from datetime import datetime, timezone
from uuid import UUID, uuid4

from sqlalchemy import and_, or_, select, func, text, case
from sqlalchemy.dialects.postgresql import insert

from app.config import settings
from app.database import SessionLocal
from app.models.maintenance import MaintenanceWindow as Window, MaintenanceTarget as Target
from app.models.maintenance import MaintenanceSuppression as Suppression
from app.services.maintenance_windows import utc

MAX_SUPPRESSIONS = 100000
KINDS = frozenset(("device", "service", "port_open", "port_resolved", "configuration_drift"))


class MaintenancePolicyError(RuntimeError):
    """Fixed failure classification. Callers must not send an unclassified alert."""


@dataclass(frozen=True)
class Decision:
    suppressed: bool
    window_uid: UUID | None = None
    matched_at: str | None = None


def _covers(instant):
    return and_(Window.starts_at <= instant, Window.ends_at > instant,
                or_(Window.cancelled_at.is_(None), Window.cancelled_at > instant))


def decide(db, *, device_uid: UUID, event_kind: str, event_ref: str,
           event_at: datetime, now: datetime | None = None) -> Decision:
    """Caller owns transaction; commit suppression before considering delivery.

    Historic coverage is retained after cancellation/expiration. Existing
    decisions are terminal while the feature is enabled. Choose one matching
    window deterministically for audit, prioritizing event-time coverage.
    """
    if not settings.maintenance_enabled:
        return Decision(False)
    if not settings.api_auth_enabled:
        raise MaintenancePolicyError("maintenance_auth_required")
    try:
        if not isinstance(device_uid, UUID) or event_kind not in KINDS:
            raise ValueError
        # References are internal check/incident IDs or archive UUIDs only.
        if (type(event_ref) is not str or not 1 <= len(event_ref) <= 64
                or not event_ref.isascii()
                or not all(c.isdigit() or c in "abcdefABCDEF-" for c in event_ref)):
            raise ValueError
        event_at = utc(event_at)
        now = utc(now if now is not None else datetime.now(timezone.utc))
        if event_at > now:
            raise ValueError
    except (ValueError, TypeError):
        raise MaintenancePolicyError("invalid_event") from None
    existing = db.scalar(select(Suppression).where(
        Suppression.device_uid == device_uid, Suppression.event_kind == event_kind,
        Suppression.event_ref == event_ref))
    if existing is not None:
        return Decision(True, existing.window_uid, existing.matched_at)
    event_match = _covers(event_at)
    delivery_match = _covers(now)
    match = db.execute(select(Window.window_uid, case((event_match, "event"), else_="delivery"))
        .join(Target, Target.window_uid == Window.window_uid)
        .where(Target.device_uid == device_uid, or_(event_match, delivery_match))
        .order_by(case((event_match, 0), else_=1), Window.starts_at, Window.window_uid)
        .limit(1)).one_or_none()
    if match is None:
        return Decision(False)
    window_uid, matched_at = match
    # Serialize only the bounded audit insertion path, not every allowed alert.
    db.execute(text("SET LOCAL lock_timeout = 1000"))
    db.execute(text("SELECT pg_advisory_xact_lock(1229997650, 172)"))
    existing = db.scalar(select(Suppression).where(
        Suppression.device_uid == device_uid, Suppression.event_kind == event_kind,
        Suppression.event_ref == event_ref))
    if existing is not None:
        return Decision(True, existing.window_uid, existing.matched_at)
    if (db.scalar(select(func.count()).select_from(Suppression)) or 0) >= MAX_SUPPRESSIONS:
        raise MaintenancePolicyError("suppression_capacity")
    db.execute(insert(Suppression).values(suppression_uid=uuid4(), window_uid=window_uid,
        device_uid=device_uid, event_kind=event_kind, event_ref=event_ref,
        event_at=event_at, decided_at=now, matched_at=matched_at)
        .on_conflict_do_nothing(constraint="uq_maintenance_suppression_event"))
    return Decision(True, window_uid, matched_at)


def notification_allowed(**event) -> bool:
    """Standalone policy transaction for immediate notification paths.

    Exceptions propagate to callers, which must fail closed for delivery.
    No database transaction is held while contacting Telegram.
    """
    if not settings.maintenance_enabled:
        return True
    with SessionLocal.begin() as db:
        db.execute(text("SET LOCAL statement_timeout = 3000"))
        db.execute(text("SET LOCAL lock_timeout = 1000"))
        return not decide(db, **event).suppressed
