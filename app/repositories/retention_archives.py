"""Read-only candidates for coordinated configuration history retention.

Never read ciphertext. A surviving comparison, unevaluated archive or active
delivery can require historical evidence. Apply remains gated until writer
coordination and bounded dependent deletion have been tested.
"""
from datetime import timedelta
from sqlalchemy import select, tuple_, or_, and_
from sqlalchemy.orm import aliased

from app.models.configuration_backup import ConfigurationArchive as Archive
from app.models.configuration_backup import ConfigurationBackupAttempt as Attempt
from app.models.configuration_diff import ConfigurationDiffRecord as Diff
from app.models.configuration_diff import ConfigurationDriftNotification as Notification
from app.repositories.retention_incidents import TERMINAL_NOTIFICATION_STATES, NOTIFICATION_MIN_AGE
from app.repositories.retention_monitoring import _has_newer
from app.services.retention_policy import DatasetPolicy, MAX_BATCH


def archive_candidates(policy: DatasetPolicy, *, now, batch_size: int):
    """Return (archive UUID, device UUID) for oldest safe lineage prefixes.

    An archive with a surviving incoming reference cannot be deleted. Its own
    comparison may be removed only atomically with the archive; otherwise the
    drift scheduler would evaluate the archive again. Consequently a fully
    linked chain may yield no candidates: retain evidence rather than sever it.
    """
    if policy.dataset != "configuration_archives":
        raise ValueError("Invalid archive dataset")
    if type(batch_size) is not int or not 1 <= batch_size <= MAX_BATCH:
        raise ValueError("Invalid retention batch size")
    cutoff = policy.cutoff(now)
    newer = aliased(Archive)
    newer_attempt = aliased(Attempt)
    # Only successful, completed archives count towards the retention floor.
    enough_newer = select(newer.archive_uid).join(
        newer_attempt, newer_attempt.id == newer.attempt_id
    ).where(
        newer.device_uid == Archive.device_uid,
        newer_attempt.outcome == "success",
        tuple_(newer.started_at, newer.archive_uid) >
        tuple_(Archive.started_at, Archive.archive_uid),
        newer.finished_at <= now,
        newer.finished_at >= newer.started_at,
    ).order_by(newer.started_at.desc(), newer.archive_uid.desc()
    ).offset(max(10, policy.keep_latest)-1).limit(1).correlate(Archive).exists()
    incoming_reference = select(Diff.current_archive_uid).where(
        Diff.previous_archive_uid == Archive.archive_uid
    ).correlate(Archive).exists()
    # Protect the predecessor of every unevaluated newer archive. Conservatively
    # keep all older snapshots for that device while its backlog exists.
    pending = aliased(Archive)
    pending_diff = aliased(Diff)
    unevaluated = select(pending.archive_uid).outerjoin(
        pending_diff, pending_diff.current_archive_uid == pending.archive_uid
    ).where(pending.device_uid == Archive.device_uid,
            pending_diff.current_archive_uid.is_(None)
    ).correlate(Archive).exists()
    notification_cutoff = now - NOTIFICATION_MIN_AGE
    protected_delivery = select(Notification.current_archive_uid).where(
        Notification.current_archive_uid == Archive.archive_uid,
        or_(Notification.status.not_in(TERMINAL_NOTIFICATION_STATES),
            Notification.lease_token.is_not(None),
            Notification.lease_until.is_not(None),
            Notification.created_at >= notification_cutoff,
            Notification.next_attempt_at >= notification_cutoff,
            Notification.sent_at >= notification_cutoff,
            and_(Notification.status == "sent", Notification.sent_at.is_(None)),
            and_(Notification.status != "sent", Notification.sent_at.is_not(None))),
    ).correlate(Archive).exists()
    return select(Archive.archive_uid, Archive.device_uid).join(
        Attempt, Attempt.id == Archive.attempt_id
    ).join(Diff, Diff.current_archive_uid == Archive.archive_uid).where(
        Attempt.outcome == "success",
        Archive.finished_at < cutoff,
        Archive.finished_at >= Archive.started_at,
        Diff.status.in_(("baseline", "changed", "unchanged")),
        Diff.evaluated_at < cutoff,
        enough_newer, ~incoming_reference, ~unevaluated, ~protected_delivery,
    ).order_by(Archive.started_at, Archive.archive_uid).limit(batch_size)


def attempt_candidates(policy: DatasetPolicy, *, now, batch_size: int):
    """Return (attempt UUID, device UUID) for old unreferenced failed attempts.

    Keep at least the most recent attempt per device, even when old. Successful
    orphan attempts are inconsistent with the archive writer and stay protected.
    """
    if policy.dataset != "backup_attempts":
        raise ValueError("Invalid backup attempt dataset")
    if type(batch_size) is not int or not 1 <= batch_size <= MAX_BATCH:
        raise ValueError("Invalid retention batch size")
    cutoff = policy.cutoff(now)
    referenced = select(Archive.archive_uid).where(
        Archive.attempt_id == Attempt.id).correlate(Attempt).exists()
    return select(Attempt.id, Attempt.device_uid).where(
        Attempt.outcome == "error",
        Attempt.finished_at.is_not(None),
        Attempt.finished_at >= Attempt.started_at,
        Attempt.finished_at < cutoff,
        ~referenced,
        _has_newer(Attempt, "device_uid", "started_at",
                   max(1, policy.keep_latest), now),
    ).order_by(Attempt.finished_at, Attempt.id).limit(batch_size)
