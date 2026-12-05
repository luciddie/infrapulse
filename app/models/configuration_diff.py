"""Confidentiality-preserving configuration comparison history."""
from datetime import datetime
from uuid import UUID

from sqlalchemy import CheckConstraint, DateTime, ForeignKey, ForeignKeyConstraint, Index, String, Uuid, UniqueConstraint
from sqlalchemy.orm import Mapped, mapped_column

from app.database import Base


class ConfigurationDiffRecord(Base):
    __tablename__ = "configuration_diffs"
    __table_args__ = (
        ForeignKeyConstraint(["current_archive_uid", "device_uid"],
            ["configuration_archives.archive_uid", "configuration_archives.device_uid"],
            ondelete="RESTRICT", name="fk_diff_current_identity"),
        ForeignKeyConstraint(["previous_archive_uid", "device_uid"],
            ["configuration_archives.archive_uid", "configuration_archives.device_uid"],
            ondelete="RESTRICT", name="fk_diff_previous_identity"),
        Index("ix_diff_device_evaluated", "device_uid", "evaluated_at"),
        Index("ix_diff_status_evaluated", "status", "evaluated_at"),
        Index("ix_diff_previous_archive", "previous_archive_uid"),
        CheckConstraint("status IN ('baseline', 'changed', 'unchanged', 'incompatible', 'error')", name="ck_diff_status"),
        CheckConstraint("error_code IS NULL OR error_code IN ('incompatible_pair', 'key_unavailable', 'invalid_archive', 'invalid_snapshot')", name="ck_diff_error"),
        CheckConstraint("(status = 'baseline' AND previous_archive_uid IS NULL) OR (status <> 'baseline' AND previous_archive_uid IS NOT NULL AND previous_archive_uid <> current_archive_uid) OR (status = 'error' AND previous_archive_uid IS NULL)", name="ck_diff_pair"),
        CheckConstraint("(status IN ('baseline', 'changed', 'unchanged') AND error_code IS NULL) OR (status = 'incompatible' AND error_code IS NOT NULL AND error_code = 'incompatible_pair') OR (status = 'error' AND error_code IS NOT NULL AND error_code <> 'incompatible_pair')", name="ck_diff_lifecycle"),
        CheckConstraint("config_interfaces_added BETWEEN 0 AND 4096 AND config_interfaces_removed BETWEEN 0 AND 4096 AND config_interfaces_modified BETWEEN 0 AND 4096 AND config_bridges_added BETWEEN 0 AND 4096 AND config_bridges_removed BETWEEN 0 AND 4096 AND config_bridges_modified BETWEEN 0 AND 4096 AND config_bridge_ports_added BETWEEN 0 AND 4096 AND config_bridge_ports_removed BETWEEN 0 AND 4096 AND config_bridge_ports_modified BETWEEN 0 AND 4096 AND config_bridge_vlans_added BETWEEN 0 AND 4096 AND config_bridge_vlans_removed BETWEEN 0 AND 4096 AND config_bridge_vlans_modified BETWEEN 0 AND 4096 AND config_vlans_added BETWEEN 0 AND 4096 AND config_vlans_removed BETWEEN 0 AND 4096 AND config_vlans_modified BETWEEN 0 AND 4096 AND config_ipv4_added BETWEEN 0 AND 4096 AND config_ipv4_removed BETWEEN 0 AND 4096 AND config_ipv4_modified BETWEEN 0 AND 4096", name="ck_diff_counts"),
        CheckConstraint("(status = 'changed' AND (config_interfaces_added + config_bridges_added + config_bridge_ports_added + config_bridge_vlans_added + config_vlans_added + config_ipv4_added + config_interfaces_removed + config_bridges_removed + config_bridge_ports_removed + config_bridge_vlans_removed + config_vlans_removed + config_ipv4_removed + config_interfaces_modified + config_bridges_modified + config_bridge_ports_modified + config_bridge_vlans_modified + config_vlans_modified + config_ipv4_modified) > 0) OR (status <> 'changed' AND (config_interfaces_added + config_bridges_added + config_bridge_ports_added + config_bridge_vlans_added + config_vlans_added + config_ipv4_added + config_interfaces_removed + config_bridges_removed + config_bridge_ports_removed + config_bridge_vlans_removed + config_vlans_removed + config_ipv4_removed + config_interfaces_modified + config_bridges_modified + config_bridge_ports_modified + config_bridge_vlans_modified + config_vlans_modified + config_ipv4_modified) = 0)", name="ck_diff_totals"),
    )

    current_archive_uid: Mapped[UUID] = mapped_column(Uuid(as_uuid=True), primary_key=True)
    previous_archive_uid: Mapped[UUID | None] = mapped_column(Uuid(as_uuid=True))
    device_uid: Mapped[UUID] = mapped_column(Uuid(as_uuid=True))
    evaluated_at: Mapped[datetime] = mapped_column(DateTime(timezone=True))
    status: Mapped[str] = mapped_column(String(16))
    error_code: Mapped[str | None] = mapped_column(String(32))
    config_interfaces_added: Mapped[int] = mapped_column(default=0, server_default="0")
    config_interfaces_removed: Mapped[int] = mapped_column(default=0, server_default="0")
    config_interfaces_modified: Mapped[int] = mapped_column(default=0, server_default="0")
    config_bridges_added: Mapped[int] = mapped_column(default=0, server_default="0")
    config_bridges_removed: Mapped[int] = mapped_column(default=0, server_default="0")
    config_bridges_modified: Mapped[int] = mapped_column(default=0, server_default="0")
    config_bridge_ports_added: Mapped[int] = mapped_column(default=0, server_default="0")
    config_bridge_ports_removed: Mapped[int] = mapped_column(default=0, server_default="0")
    config_bridge_ports_modified: Mapped[int] = mapped_column(default=0, server_default="0")
    config_bridge_vlans_added: Mapped[int] = mapped_column(default=0, server_default="0")
    config_bridge_vlans_removed: Mapped[int] = mapped_column(default=0, server_default="0")
    config_bridge_vlans_modified: Mapped[int] = mapped_column(default=0, server_default="0")
    config_vlans_added: Mapped[int] = mapped_column(default=0, server_default="0")
    config_vlans_removed: Mapped[int] = mapped_column(default=0, server_default="0")
    config_vlans_modified: Mapped[int] = mapped_column(default=0, server_default="0")
    config_ipv4_added: Mapped[int] = mapped_column(default=0, server_default="0")
    config_ipv4_removed: Mapped[int] = mapped_column(default=0, server_default="0")
    config_ipv4_modified: Mapped[int] = mapped_column(default=0, server_default="0")


class ConfigurationDriftNotification(Base):
    """One bounded notification per changed archive; no message or destination stored."""
    __tablename__ = "configuration_drift_notifications"
    __table_args__ = (
        Index("ix_drift_notification_due", "status", "next_attempt_at", "current_archive_uid"),
        CheckConstraint("status IN ('pending', 'sending', 'sent', 'failed', 'expired', 'suppressed')", name="ck_drift_notification_status"),
        CheckConstraint("attempts BETWEEN 0 AND 5", name="ck_drift_notification_attempts"),
        CheckConstraint("(status = 'sending' AND lease_token IS NOT NULL AND lease_until IS NOT NULL) OR (status <> 'sending' AND lease_token IS NULL AND lease_until IS NULL)", name="ck_drift_notification_lease"),
        CheckConstraint("(status = 'sent' AND sent_at IS NOT NULL) OR (status <> 'sent' AND sent_at IS NULL)", name="ck_drift_notification_sent"),
    )

    current_archive_uid: Mapped[UUID] = mapped_column(Uuid(as_uuid=True),
        ForeignKey("configuration_diffs.current_archive_uid", ondelete="RESTRICT"), primary_key=True)
    status: Mapped[str] = mapped_column(String(16))
    attempts: Mapped[int]
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True))
    next_attempt_at: Mapped[datetime] = mapped_column(DateTime(timezone=True))
    lease_token: Mapped[UUID | None] = mapped_column(Uuid(as_uuid=True))
    lease_until: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    sent_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
