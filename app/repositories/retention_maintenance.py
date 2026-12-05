"""Read-only maintenance history eligibility.

Keep suppression audit intact until replay safety is established. Windows
with historical evidence, pending delivery or unevaluated archives remain
protected even after expiration. No mutation is performed by this module.
"""
from sqlalchemy import select, func, or_, and_
from sqlalchemy.orm import aliased

from app.models.maintenance import MaintenanceWindow as Window, MaintenanceTarget as Target
from app.models.maintenance import MaintenanceSuppression as Suppression
from app.models.port_alert import PortAlertRuleRecord as Rule, PortIncident as Incident, PortNotification as Notification
from app.models.configuration_backup import ConfigurationArchive as Archive
from app.models.configuration_diff import ConfigurationDiffRecord as Diff
from app.models.configuration_diff import ConfigurationDriftNotification as DriftNotification
from app.repositories.retention_incidents import TERMINAL_NOTIFICATION_STATES
from app.services.retention_policy import DatasetPolicy, MAX_BATCH


def maintenance_candidates(policy: DatasetPolicy, *, now, batch_size: int):
    """Return bounded (window UUID, window UUID) candidates.

    Original end, rather than cancellation alone, must be older than cutoff.
    This conservative rule retains cancelled scheduled windows longer.
    A future executor must coordinate maintenance writer locks and revalidate
    before explicitly removing targets and their parent window.
    """
    if policy.dataset != "maintenance_history":
        raise ValueError("Invalid maintenance dataset")
    if type(batch_size) is not int or not 1 <= batch_size <= MAX_BATCH:
        raise ValueError("Invalid retention batch size")
    cutoff = policy.cutoff(now)
    audit_exists = select(Suppression.suppression_uid).where(
        Suppression.window_uid == Window.window_uid).correlate(Window).exists()
    # Protect any targeted device with outstanding port events, including
    # unresolved incidents that may still produce a recovery notification.
    port_work = select(Target.device_uid).join(
        Rule, Rule.device_uid == Target.device_uid
    ).join(Incident, Incident.rule_id == Rule.id).outerjoin(
        Notification, Notification.incident_id == Incident.id
    ).where(Target.window_uid == Window.window_uid,
            or_(Incident.status != "resolved", Incident.resolved_at.is_(None),
                Notification.status.not_in(TERMINAL_NOTIFICATION_STATES),
                Notification.lease_token.is_not(None),
                Notification.lease_until.is_not(None))
    ).correlate(Window).exists()
    # An unevaluated archive may later need historical event-time coverage.
    archive_work = select(Target.device_uid).join(
        Archive, Archive.device_uid == Target.device_uid
    ).outerjoin(Diff, Diff.current_archive_uid == Archive.archive_uid
    ).outerjoin(DriftNotification,
                DriftNotification.current_archive_uid == Archive.archive_uid
    ).where(Target.window_uid == Window.window_uid,
            or_(Diff.current_archive_uid.is_(None),
                DriftNotification.status.not_in(TERMINAL_NOTIFICATION_STATES),
                DriftNotification.lease_token.is_not(None),
                DriftNotification.lease_until.is_not(None))
    ).correlate(Window).exists()
    # A running capture can finish later; do not assume there is no backlog.
    from app.models.configuration_backup import ConfigurationBackupAttempt as Attempt
    running_capture = select(Target.device_uid).join(
        Attempt, Attempt.device_uid == Target.device_uid
    ).where(Target.window_uid == Window.window_uid,
            Attempt.outcome == "running").correlate(Window).exists()
    stmt = select(Window.window_uid, Window.window_uid).where(
        Window.ends_at < cutoff,
        Window.starts_at >= Window.created_at,
        Window.ends_at > Window.starts_at,
        or_(Window.cancelled_at.is_(None),
            and_(Window.cancelled_at >= Window.created_at,
                 Window.cancelled_at < Window.ends_at)),
        ~audit_exists, ~port_work, ~archive_work, ~running_capture,
    )
    if policy.keep_latest:
        newer = aliased(Window)
        # Maintenance windows have no single parent; preserve the newest
        # configured number globally, including scheduled windows.
        enough_newer = select(newer.window_uid).where(
            or_(newer.created_at > Window.created_at,
                and_(newer.created_at == Window.created_at,
                     newer.window_uid > Window.window_uid)),
            newer.created_at <= now,
        ).order_by(newer.created_at.desc(), newer.window_uid.desc()
        ).offset(policy.keep_latest - 1).limit(1).correlate(Window).exists()
        stmt = stmt.where(enough_newer)
    return stmt.order_by(Window.ends_at, Window.window_uid).limit(batch_size)


def suppression_cleanup_supported() -> bool:
    """Explicitly defer audit deletion; terminal replay safety is unproven."""
    return False
