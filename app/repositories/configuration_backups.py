"""Transactional encrypted archive storage. Callers own transactions."""
from datetime import datetime, timedelta
from ipaddress import IPv4Address
from uuid import uuid4

from sqlalchemy import select, func
from sqlalchemy.orm import Session

from app.models.configuration_backup import ConfigurationArchive, ConfigurationBackupAttempt
from app.repositories.topology import lock_target
from app.services.backup_crypto import ArchiveMetadata, EncryptedArchive, encrypt_archive

MAX_ARCHIVES_PER_DEVICE = 128
MAX_ATTEMPTS_PER_DEVICE = 4096
STALE_ATTEMPT_SECONDS = 600
ERROR_CODES = frozenset(("timeout", "authentication", "transport", "protocol",
    "unsupported", "limit", "identity_changed", "denied", "crypto", "interrupted", "storage"))


class BackupStorageError(ValueError):
    """Fixed storage error code."""


def _aware(value):
    if not isinstance(value, datetime) or value.utcoffset() is None:
        raise BackupStorageError("storage")


def reserve_attempt(db: Session, *, device_id, device_uid, expected_ip, now,
                    interval_seconds=3600):
    """Serialize reservations using the inventory row lock; no network I/O."""
    _aware(now)
    if type(interval_seconds) is not int or not 3600 <= interval_seconds <= 2592000:
        raise BackupStorageError("storage")
    ip = str(IPv4Address(expected_ip))
    lock_target(db, device_id, device_uid, ip)
    running = db.scalar(select(ConfigurationBackupAttempt).where(
        ConfigurationBackupAttempt.device_uid == device_uid,
        ConfigurationBackupAttempt.outcome == "running").with_for_update())
    if running is not None:
        if now - running.started_at < timedelta(seconds=STALE_ATTEMPT_SECONDS):
            return None
        running.outcome = "error"
        running.error_code = "interrupted"
        running.finished_at = now
        db.flush()
    last = db.scalar(select(func.max(ConfigurationBackupAttempt.started_at)).where(
        ConfigurationBackupAttempt.device_uid == device_uid))
    if last is not None and now - last < timedelta(seconds=interval_seconds):
        return None
    attempts = db.scalar(select(func.count()).select_from(ConfigurationBackupAttempt).where(
        ConfigurationBackupAttempt.device_uid == device_uid))
    archives = db.scalar(select(func.count()).select_from(ConfigurationArchive).where(
        ConfigurationArchive.device_uid == device_uid))
    if attempts >= MAX_ATTEMPTS_PER_DEVICE or archives >= MAX_ARCHIVES_PER_DEVICE:
        raise BackupStorageError("limit")
    row = ConfigurationBackupAttempt(id=uuid4(), device_uid=device_uid,
        expected_ip=ip, started_at=now, outcome="running")
    db.add(row)
    db.flush()
    return row.id


def finish_error(db: Session, attempt_id, *, now, code):
    _aware(now)
    if code not in ERROR_CODES:
        raise BackupStorageError("storage")
    row = db.scalar(select(ConfigurationBackupAttempt).where(
        ConfigurationBackupAttempt.id == attempt_id).with_for_update())
    if row is None or row.outcome != "running":
        return False
    if now < row.started_at:
        raise BackupStorageError("storage")
    row.finished_at = now
    row.outcome = "error"
    row.error_code = code
    db.flush()
    return True


def save_archive(db: Session, *, attempt_id, device_id, metadata: ArchiveMetadata,
                 payload: bytes, keyring):
    """Encrypt before insertion; close only the matching active reservation."""
    metadata.associated_data()
    lock_target(db, device_id, metadata.device_uid, str(metadata.expected_ip))
    row = db.scalar(select(ConfigurationBackupAttempt).where(
        ConfigurationBackupAttempt.id == attempt_id).with_for_update())
    if (row is None or row.outcome != "running"
            or row.device_uid != metadata.device_uid
            or row.expected_ip != str(metadata.expected_ip)
            or metadata.started_at < row.started_at
            or metadata.finished_at - row.started_at >= timedelta(seconds=STALE_ATTEMPT_SECONDS)):
        raise BackupStorageError("interrupted")
    count = db.scalar(select(func.count()).select_from(ConfigurationArchive).where(
        ConfigurationArchive.device_uid == metadata.device_uid))
    if count >= MAX_ARCHIVES_PER_DEVICE:
        raise BackupStorageError("limit")
    envelope = encrypt_archive(payload, metadata, keyring)
    archive = ConfigurationArchive(archive_uid=metadata.archive_uid,
        attempt_id=attempt_id, device_uid=metadata.device_uid,
        expected_ip=str(metadata.expected_ip), schema_version=metadata.schema_version,
        started_at=metadata.started_at, finished_at=metadata.finished_at,
        key_id=metadata.key_id, payload_size=len(payload),
        nonce=envelope.nonce, ciphertext=envelope.ciphertext)
    db.add(archive)
    row.outcome = "success"
    row.finished_at = metadata.finished_at
    db.flush()
    return archive.archive_uid


def archive_metadata(row):
    return ArchiveMetadata(row.archive_uid, row.device_uid, IPv4Address(row.expected_ip),
        row.schema_version, row.started_at, row.finished_at, row.key_id)


def archive_envelope(row):
    return EncryptedArchive(row.nonce, row.ciphertext)
