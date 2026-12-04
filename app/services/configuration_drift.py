"""Bounded drift history evaluation; no network I/O or plaintext persistence."""
from datetime import datetime, timezone
from time import monotonic

from sqlalchemy import select, text, tuple_
from sqlalchemy.dialects.postgresql import insert

from app.database import SessionLocal
from app.models.configuration_backup import ConfigurationArchive as Archive, ConfigurationBackupAttempt as Attempt
from app.models.configuration_diff import ConfigurationDiffRecord as Record
from app.services.archive_comparison import load_verified_archive, validate_pair
from app.services.backup_crypto import ArchiveCryptoError
from app.services.drift_notification_outbox import enqueue, enabled
from app.services.configuration_diff import ConfigurationDiffError, read_snapshot, compare_snapshots


def evaluate_one(db, archive_uid, keyring, *, can_dispatch=lambda: True, notifications_since=None):
    """Caller owns transaction. Lock the newer archive and insert once."""
    if not can_dispatch():
        return None
    current = db.scalar(select(Archive).where(Archive.archive_uid == archive_uid)
                        .with_for_update())
    if current is None or db.get(Record, archive_uid) is not None:
        return None
    previous_uid = db.scalar(select(Archive.archive_uid)
        .join(Attempt, Attempt.id == Archive.attempt_id)
        .where(Archive.device_uid == current.device_uid, Attempt.outcome == "success",
               tuple_(Archive.started_at, Archive.archive_uid) <
               tuple_(current.started_at, current.archive_uid))
        .order_by(Archive.started_at.desc(), Archive.archive_uid.desc()).limit(1))
    values = {"current_archive_uid": archive_uid, "previous_archive_uid": previous_uid,
              "device_uid": current.device_uid, "status": "baseline", "error_code": None}
    try:
        newer, right = load_verified_archive(db, archive_uid, keyring)
        if previous_uid is None:
            if newer.schema_version != 1:
                raise ConfigurationDiffError("Invalid configuration snapshot")
            read_snapshot(right)
        else:
            older, left = load_verified_archive(db, previous_uid, keyring)
            try:
                validate_pair(older, newer)
            except ConfigurationDiffError:
                values.update(status="incompatible", error_code="incompatible_pair")
            else:
                result = compare_snapshots(left, right)
                values["status"] = "changed" if result.changed else "unchanged"
                for resource, counts in result.counts.items():
                    for kind, count in counts.items():
                        values[resource + "_" + kind] = count
    except ArchiveCryptoError as exc:
        values.update(status="error", error_code="key_unavailable"
                      if str(exc) == "Archive key unavailable" else "invalid_archive")
    except ConfigurationDiffError as exc:
        values.update(status="error", error_code="invalid_snapshot"
                      if str(exc) == "Invalid configuration snapshot" else "invalid_archive")
    except ValueError:
        values.update(status="error", error_code="invalid_archive")
    if not can_dispatch():
        return None
    values["evaluated_at"] = datetime.now(timezone.utc)
    inserted = db.execute(insert(Record).values(**values)
                          .on_conflict_do_nothing(index_elements=[Record.current_archive_uid])
                          .returning(Record.current_archive_uid)).scalar_one_or_none()
    if inserted is not None:
        enqueue(db, values, captured_at=current.finished_at, now=values["evaluated_at"],
                enabled_since=notifications_since)
        return values["status"]
    return None


class DriftScheduler:
    """Process at most one pending archive per 60 seconds, including catch-up."""
    def __init__(self, targets=(), keyring=None, *, clock=monotonic):
        self._uids = tuple(profile.device_uid for profile, _ in targets)
        self._keys = keyring
        self._clock = clock
        self._due = 0.0
        self._notifications_since = datetime.now(timezone.utc) if enabled() else None

    def run_due(self, *, can_dispatch=lambda: True, stop_event=None):
        def permitted():
            return (stop_event is None or not stop_event.is_set()) and can_dispatch()
        if not self._uids or self._keys is None or self._clock() < self._due or not permitted():
            return None
        try:
            with SessionLocal.begin() as db:
                db.execute(text("SET LOCAL statement_timeout = 3000"))
                db.execute(text("SET LOCAL lock_timeout = 1000"))
                uid = db.scalar(select(Archive.archive_uid)
                    .join(Attempt, Attempt.id == Archive.attempt_id)
                    .outerjoin(Record, Record.current_archive_uid == Archive.archive_uid)
                    .where(Archive.device_uid.in_(self._uids), Attempt.outcome == "success",
                           Record.current_archive_uid.is_(None))
                    .order_by(Archive.started_at, Archive.archive_uid).limit(1))
                if uid is not None:
                    return evaluate_one(db, uid, self._keys, can_dispatch=permitted,
                                        notifications_since=self._notifications_since)
        finally:
            self._due = self._clock() + 60
