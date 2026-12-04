"""Trusted archive comparison, independent of HTTP and network collection."""
from sqlalchemy import select
from sqlalchemy.orm import undefer

from app.models.configuration_backup import ConfigurationArchive, ConfigurationBackupAttempt
from app.repositories.configuration_backups import archive_metadata, archive_envelope
from app.services.backup_crypto import decrypt_archive
from app.services.configuration_diff import compare_snapshots, ConfigurationDiffError


def load_verified_archive(db, archive_uid, keyring):
    """Load a successful archive and authenticate content and metadata."""
    row = db.scalar(select(ConfigurationArchive)
        .join(ConfigurationBackupAttempt, ConfigurationBackupAttempt.id == ConfigurationArchive.attempt_id)
        .where(ConfigurationArchive.archive_uid == archive_uid,
               ConfigurationBackupAttempt.outcome == "success")
        .options(undefer(ConfigurationArchive.nonce), undefer(ConfigurationArchive.ciphertext)))
    if row is None:
        raise ConfigurationDiffError("Archive unavailable")
    metadata = archive_metadata(row)
    payload = decrypt_archive(archive_envelope(row), metadata, keyring)
    if len(payload) != row.payload_size:
        raise ConfigurationDiffError("Archive size mismatch")
    return metadata, payload


def validate_pair(previous, current):
    if (previous.archive_uid == current.archive_uid
            or previous.device_uid != current.device_uid
            or previous.expected_ip != current.expected_ip
            or previous.schema_version != 1 or current.schema_version != 1
            or previous.started_at >= current.started_at
            or previous.finished_at > current.started_at):
        raise ConfigurationDiffError("Incompatible archive pair")


def compare_archives(db, previous_uid, current_uid, keyring, *, include_details=False):
    if previous_uid == current_uid:
        raise ConfigurationDiffError("Incompatible archive pair")
    previous, left = load_verified_archive(db, previous_uid, keyring)
    current, right = load_verified_archive(db, current_uid, keyring)
    validate_pair(previous, current)
    return compare_snapshots(left, right, include_details=include_details)
