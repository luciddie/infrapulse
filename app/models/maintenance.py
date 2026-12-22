"""Durable finite maintenance windows and historical target identities."""
from datetime import datetime
from uuid import UUID

from sqlalchemy import CheckConstraint, DateTime, UniqueConstraint, ForeignKey, Index, Integer, String, Uuid
from sqlalchemy.orm import Mapped, mapped_column

from app.database import Base


class MaintenanceWindow(Base):
    __tablename__ = "maintenance_windows"
    __table_args__ = (
        Index("ix_maintenance_window_interval", "starts_at", "ends_at"),
        CheckConstraint("starts_at >= created_at AND ends_at > starts_at AND ends_at <= starts_at + interval '7 days' AND starts_at <= created_at + interval '90 days'", name="ck_maintenance_window_interval"),
        CheckConstraint("cancelled_at IS NULL OR (cancelled_at >= created_at AND cancelled_at < ends_at)", name="ck_maintenance_window_cancel"),
        CheckConstraint("length(btrim(reason)) BETWEEN 1 AND 255", name="ck_maintenance_window_reason"),
        CheckConstraint("(target_type = 'device' AND source_group_id IS NULL AND source_group_name IS NULL) OR (target_type = 'group' AND source_group_id IS NOT NULL AND source_group_id > 0 AND source_group_name IS NOT NULL)", name="ck_maintenance_window_scope"),
    )

    window_uid: Mapped[UUID] = mapped_column(Uuid(as_uuid=True), primary_key=True)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True))
    starts_at: Mapped[datetime] = mapped_column(DateTime(timezone=True))
    ends_at: Mapped[datetime] = mapped_column(DateTime(timezone=True))
    cancelled_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    reason: Mapped[str] = mapped_column(String(255))
    target_type: Mapped[str] = mapped_column(String(16))
    site_id: Mapped[int | None] = mapped_column(
        ForeignKey("sites.id", ondelete="SET NULL"), nullable=True, index=True
    )
    source_group_id: Mapped[int | None] = mapped_column(Integer)
    source_group_name: Mapped[str | None] = mapped_column(String(80))


class MaintenanceTarget(Base):
    __tablename__ = "maintenance_targets"
    __table_args__ = (
        Index("ix_maintenance_target_device", "device_uid", "window_uid"),
    )

    window_uid: Mapped[UUID] = mapped_column(
        Uuid(as_uuid=True), ForeignKey("maintenance_windows.window_uid", ondelete="CASCADE"), primary_key=True)
    # No inventory FK: deleting/recreating a device must not erase or transfer history.
    device_uid: Mapped[UUID] = mapped_column(Uuid(as_uuid=True), primary_key=True)


class MaintenanceSuppression(Base):
    __tablename__ = "maintenance_suppressions"
    __table_args__ = (
        UniqueConstraint("event_kind", "event_ref", "device_uid", name="uq_maintenance_suppression_event"),
        Index("ix_maintenance_suppression_decided", "decided_at", "suppression_uid"),
        Index("ix_maintenance_suppression_window", "window_uid"),
        CheckConstraint("event_kind IN ('device', 'service', 'port_open', 'port_resolved', 'configuration_drift')", name="ck_maintenance_suppression_kind"),
        CheckConstraint("event_at <= decided_at", name="ck_maintenance_suppression_time"),
        CheckConstraint("matched_at IN ('event', 'delivery')", name="ck_maintenance_suppression_match"),
    )

    suppression_uid: Mapped[UUID] = mapped_column(Uuid(as_uuid=True), primary_key=True)
    window_uid: Mapped[UUID] = mapped_column(Uuid(as_uuid=True), ForeignKey("maintenance_windows.window_uid", ondelete="RESTRICT"))
    device_uid: Mapped[UUID] = mapped_column(Uuid(as_uuid=True))
    event_kind: Mapped[str] = mapped_column(String(32))
    event_ref: Mapped[str] = mapped_column(String(64))
    event_at: Mapped[datetime] = mapped_column(DateTime(timezone=True))
    decided_at: Mapped[datetime] = mapped_column(DateTime(timezone=True))
    matched_at: Mapped[str] = mapped_column(String(16))
