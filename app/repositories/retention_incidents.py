"""Read-only incident retention candidates; never delete notification rows alone."""
from datetime import timedelta
from sqlalchemy import select, or_, and_
from app.models.incident import Incident
from app.models.service_incident import ServiceIncident
from app.models.port_alert import PortIncident, PortNotification
from app.repositories.retention_monitoring import _has_newer
from app.services.retention_policy import DatasetPolicy, MAX_BATCH

INCIDENT_DATASETS = frozenset(("device_incidents", "service_incidents", "port_incidents"))
TERMINAL_NOTIFICATION_STATES = ("sent", "failed", "expired", "suppressed")
NOTIFICATION_MIN_AGE = timedelta(days=90)


def incident_candidates(policy: DatasetPolicy, *, now, batch_size: int):
    """Bounded oldest-first (incident ID, parent ID) candidates.

    Port notifications remain attached until their resolved parent can be
    deleted with them. A future executor must lock and recheck all dependent
    records in the same transaction, counting children toward its row budget.
    """
    if type(batch_size) is not int or not 1 <= batch_size <= MAX_BATCH:
        raise ValueError("Invalid retention batch size")
    cutoff = policy.cutoff(now)
    if policy.dataset == "device_incidents":
        model, subject = Incident, "device_id"
    elif policy.dataset == "service_incidents":
        model, subject = ServiceIncident, "service_id"
    elif policy.dataset == "port_incidents":
        model, subject = PortIncident, "rule_id"
    else:
        raise ValueError("Unsupported incident retention dataset")

    stmt = select(model.id, getattr(model, subject)).where(
        model.status == "resolved",
        model.resolved_at.is_not(None),
        model.resolved_at >= model.started_at,
        model.resolved_at < cutoff,
    )
    if policy.keep_latest:
        stmt = stmt.where(_has_newer(model, subject, "resolved_at",
                                    policy.keep_latest, now))
    if policy.dataset == "port_incidents":
        notification = PortNotification
        # Both event creation and last recorded delivery must be old enough.
        # Unknown/inconsistent delivery state is protected, including leases
        # left by an interrupted sender.
        notification_cutoff = now - NOTIFICATION_MIN_AGE
        protected = select(notification.id).where(
            notification.incident_id == model.id,
            or_(
                notification.status.not_in(TERMINAL_NOTIFICATION_STATES),
                notification.lease_token.is_not(None),
                notification.lease_until.is_not(None),
                notification.created_at >= notification_cutoff,
                notification.next_attempt_at >= notification_cutoff,
                notification.sent_at >= notification_cutoff,
                and_(notification.status == "sent", notification.sent_at.is_(None)),
                and_(notification.status != "sent", notification.sent_at.is_not(None)),
            )
        ).correlate(model).exists()
        stmt = stmt.where(~protected)
    return stmt.order_by(model.resolved_at, model.id).limit(batch_size)
