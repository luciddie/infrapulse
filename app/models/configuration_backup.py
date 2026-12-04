"""Encrypted configuration history, independent of inventory deletion."""
from datetime import datetime
from uuid import UUID

from sqlalchemy import (CheckConstraint, DateTime, ForeignKeyConstraint, Index,
                        LargeBinary, String, UniqueConstraint, Uuid, text)
from sqlalchemy.orm import Mapped, mapped_column, deferred

from app.database import Base


class ConfigurationBackupAttempt(Base):
    __tablename__ = "configuration_backup_attempts"
    __table_args__ = (
        UniqueConstraint("id", "device_uid", "expected_ip", name="uq_backup_attempt_identity"),
        Index("ix_backup_attempt_device_started", "device_uid", "started_at"),
        Index("uq_backup_running_device", "device_uid", unique=True,
              postgresql_where=text("outcome = 'running'")),
        CheckConstraint("outcome IN ('running', 'success', 'error')", name="ck_backup_attempt_outcome"),
        CheckConstraint("error_code IS NULL OR error_code IN ('timeout', 'authentication', 'transport', 'protocol', 'unsupported', 'limit', 'identity_changed', 'denied', 'crypto', 'interrupted', 'storage')", name="ck_backup_attempt_error"),
        CheckConstraint("(outcome = 'running' AND finished_at IS NULL AND error_code IS NULL) OR (outcome = 'success' AND finished_at IS NOT NULL AND error_code IS NULL) OR (outcome = 'error' AND finished_at IS NOT NULL AND error_code IS NOT NULL)", name="ck_backup_attempt_lifecycle"),
        CheckConstraint("finished_at IS NULL OR finished_at >= started_at", name="ck_backup_attempt_time"),
    )

    id: Mapped[UUID] = mapped_column(Uuid(as_uuid=True), primary_key=True)
    device_uid: Mapped[UUID] = mapped_column(Uuid(as_uuid=True))
    expected_ip: Mapped[str] = mapped_column(String(15))
    started_at: Mapped[datetime] = mapped_column(DateTime(timezone=True))
    finished_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    outcome: Mapped[str] = mapped_column(String(16))
    error_code: Mapped[str | None] = mapped_column(String(32))


class ConfigurationArchive(Base):
    __tablename__ = "configuration_archives"
    __table_args__ = (
        ForeignKeyConstraint(["attempt_id", "device_uid", "expected_ip"],
            ["configuration_backup_attempts.id", "configuration_backup_attempts.device_uid",
             "configuration_backup_attempts.expected_ip"], ondelete="RESTRICT",
            name="fk_archive_attempt_identity"),
        UniqueConstraint("archive_uid", "device_uid", name="uq_archive_device_identity"),
        UniqueConstraint("attempt_id", name="uq_archive_attempt"),
        UniqueConstraint("key_id", "nonce", name="uq_archive_key_nonce"),
        Index("ix_archive_device_started", "device_uid", "started_at"),
        CheckConstraint("schema_version BETWEEN 1 AND 65535", name="ck_archive_schema"),
        CheckConstraint("finished_at >= started_at", name="ck_archive_time"),
        CheckConstraint("octet_length(nonce) = 12", name="ck_archive_nonce"),
        CheckConstraint("payload_size BETWEEN 1 AND 2097152 AND octet_length(ciphertext) = payload_size + 48", name="ck_archive_size"),
    )

    archive_uid: Mapped[UUID] = mapped_column(Uuid(as_uuid=True), primary_key=True)
    attempt_id: Mapped[UUID] = mapped_column(Uuid(as_uuid=True))
    device_uid: Mapped[UUID] = mapped_column(Uuid(as_uuid=True))
    expected_ip: Mapped[str] = mapped_column(String(15))
    schema_version: Mapped[int]
    started_at: Mapped[datetime] = mapped_column(DateTime(timezone=True))
    finished_at: Mapped[datetime] = mapped_column(DateTime(timezone=True))
    key_id: Mapped[str] = mapped_column(String(64))
    payload_size: Mapped[int]
    nonce: Mapped[bytes] = mapped_column(LargeBinary, deferred=True)
    ciphertext: Mapped[bytes] = mapped_column(LargeBinary, deferred=True)
