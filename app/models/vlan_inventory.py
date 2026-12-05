"""Latest VLAN observation and durable collection reservation per device."""
from datetime import datetime
from uuid import UUID

from sqlalchemy import CheckConstraint, DateTime, ForeignKey, Index, String, Uuid
from sqlalchemy.dialects.postgresql import JSONB
from sqlalchemy.orm import Mapped, mapped_column

from app.database import Base


class VlanInventoryRecord(Base):
    __tablename__ = "vlan_inventory"
    __table_args__ = (
        Index("ix_vlan_inventory_outcome_started", "outcome", "attempt_started_at"),
        CheckConstraint("outcome IN ('running', 'success', 'error')", name="ck_vlan_attempt_status"),
        CheckConstraint("error_code IS NULL OR error_code IN ('timeout', 'authentication', 'transport', 'protocol', 'unsupported', 'limit', 'identity_changed', 'denied', 'interrupted', 'storage', 'tls_config')", name="ck_vlan_attempt_error"),
        CheckConstraint("(outcome = 'running' AND attempt_finished_at IS NULL AND error_code IS NULL) OR (outcome = 'success' AND attempt_finished_at IS NOT NULL AND error_code IS NULL) OR (outcome = 'error' AND attempt_finished_at IS NOT NULL AND error_code IS NOT NULL)", name="ck_vlan_attempt_lifecycle"),
        CheckConstraint("attempt_finished_at IS NULL OR attempt_finished_at >= attempt_started_at", name="ck_vlan_attempt_time"),
        CheckConstraint("(observed_started_at IS NULL AND observed_finished_at IS NULL AND observation_ip IS NULL AND projection IS NULL) OR (observed_started_at IS NOT NULL AND observed_finished_at IS NOT NULL AND observation_ip IS NOT NULL AND projection IS NOT NULL AND observed_finished_at >= observed_started_at AND observed_finished_at <= COALESCE(attempt_finished_at, attempt_started_at))", name="ck_vlan_observation_lifecycle"),
        CheckConstraint("outcome <> 'success' OR (projection IS NOT NULL AND observation_ip = expected_ip AND observed_started_at >= attempt_started_at AND observed_finished_at = attempt_finished_at)", name="ck_vlan_observation_success"),
        CheckConstraint("projection IS NULL OR (jsonb_typeof(projection) = 'object' AND octet_length(projection::text) <= 8388608)", name="ck_vlan_projection_size"),
    )

    device_uid: Mapped[UUID] = mapped_column(Uuid(as_uuid=True), ForeignKey("devices.device_uid", ondelete="CASCADE"), primary_key=True)
    attempt_uid: Mapped[UUID] = mapped_column(Uuid(as_uuid=True))
    expected_ip: Mapped[str] = mapped_column(String(15))
    attempt_started_at: Mapped[datetime] = mapped_column(DateTime(timezone=True))
    attempt_finished_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    outcome: Mapped[str] = mapped_column(String(16))
    error_code: Mapped[str | None] = mapped_column(String(32), nullable=True)
    observation_ip: Mapped[str | None] = mapped_column(String(15), nullable=True)
    observed_started_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    observed_finished_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    projection: Mapped[dict | None] = mapped_column(JSONB(none_as_null=True), nullable=True, deferred=True)
