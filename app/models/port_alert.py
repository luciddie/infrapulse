"""Persistent port alert rules and incident history."""
from datetime import datetime
from uuid import UUID

from sqlalchemy import (BigInteger, Boolean, CheckConstraint, DateTime, Float,
                        ForeignKey, Index, String, UniqueConstraint, Uuid, func, text)
from sqlalchemy.orm import Mapped, mapped_column

from app.database import Base


class PortAlertRuleRecord(Base):
    __tablename__ = "port_alert_rules"
    __table_args__ = (
        UniqueConstraint("device_uid", "collector", "interface_key", "kind", name="uq_port_alert_rule_identity"),
        CheckConstraint("collector IN ('snmp', 'routeros')", name="ck_port_alert_collector"),
        CheckConstraint("kind IN ('link_down', 'flapping', 'utilization', 'errors', 'discards')", name="ck_port_alert_kind"),
        CheckConstraint("max_gap_seconds BETWEEN 1 AND 3600", name="ck_port_alert_gap"),
        CheckConstraint("consecutive BETWEEN 2 AND 20", name="ck_port_alert_streak"),
        CheckConstraint("flap_window_seconds BETWEEN 60 AND 3600 AND flap_threshold BETWEEN 2 AND 100", name="ck_port_alert_flap"),
        CheckConstraint("""(
            kind IN ('link_down', 'flapping') AND open_threshold IS NULL AND recovery_threshold IS NULL
        ) OR (
            kind IN ('utilization', 'errors', 'discards')
            AND open_threshold IS NOT NULL AND recovery_threshold IS NOT NULL
            AND open_threshold > recovery_threshold AND recovery_threshold >= 0
            AND open_threshold < 'Infinity'::double precision
            AND (kind <> 'utilization' OR open_threshold <= 100)
        )""", name="ck_port_alert_thresholds"),
    )

    id: Mapped[int] = mapped_column(BigInteger, primary_key=True)
    device_uid: Mapped[UUID] = mapped_column(Uuid(as_uuid=True))
    collector: Mapped[str] = mapped_column(String(32))
    interface_key: Mapped[str] = mapped_column(String(128))
    expected_name: Mapped[str] = mapped_column(String(255))
    expected_mac: Mapped[str | None] = mapped_column(String(17))
    kind: Mapped[str] = mapped_column(String(32))
    enabled: Mapped[bool] = mapped_column(Boolean, default=False, server_default=text("false"))
    max_gap_seconds: Mapped[int] = mapped_column(default=900)
    consecutive: Mapped[int | None]
    flap_window_seconds: Mapped[int] = mapped_column(default=600)
    flap_threshold: Mapped[int] = mapped_column(default=4)
    open_threshold: Mapped[float | None] = mapped_column(Float)
    recovery_threshold: Mapped[float | None] = mapped_column(Float)
    allow_estimated: Mapped[bool] = mapped_column(Boolean, default=False, server_default=text("false"))
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), server_default=func.now())
    evaluate_after: Mapped[datetime] = mapped_column(DateTime(timezone=True), server_default=func.now())
    cursor_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    last_outcome: Mapped[str | None] = mapped_column(String(64))


class PortIncident(Base):
    __tablename__ = "port_incidents"
    __table_args__ = (
        Index("uq_port_incident_open_rule", "rule_id", unique=True, postgresql_where=text("status = 'open'")),
        Index("ix_port_incident_rule_started", "rule_id", "started_at"),
        CheckConstraint("status IN ('open', 'resolved')", name="ck_port_incident_status"),
        CheckConstraint("(status = 'open' AND resolved_at IS NULL AND recovery_reason IS NULL) OR (status = 'resolved' AND resolved_at IS NOT NULL AND resolved_at >= started_at AND recovery_reason IS NOT NULL)", name="ck_port_incident_lifecycle"),
    )

    id: Mapped[int] = mapped_column(BigInteger, primary_key=True)
    rule_id: Mapped[int] = mapped_column(BigInteger, ForeignKey("port_alert_rules.id", ondelete="RESTRICT"))
    status: Mapped[str] = mapped_column(String(16))
    reason: Mapped[str] = mapped_column(String(64))
    started_at: Mapped[datetime] = mapped_column(DateTime(timezone=True))
    opened_value: Mapped[float | None] = mapped_column(Float)
    resolved_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    recovery_reason: Mapped[str | None] = mapped_column(String(64))
    resolved_value: Mapped[float | None] = mapped_column(Float)


class PortNotification(Base):
    """Durable event; no credentials or destination stored."""
    __tablename__ = "port_notifications"
    __table_args__ = (
        UniqueConstraint("incident_id", "event", name="uq_port_notification_event"),
        Index("ix_port_notification_due", "status", "next_attempt_at", "id"),
        CheckConstraint("event IN ('open', 'resolved')", name="ck_port_notification_event"),
        CheckConstraint("status IN ('pending', 'sending', 'sent', 'failed', 'expired', 'suppressed')", name="ck_port_notification_status"),
        CheckConstraint("attempts BETWEEN 0 AND 5", name="ck_port_notification_attempts"),
        CheckConstraint("(status = 'sending' AND lease_token IS NOT NULL AND lease_until IS NOT NULL) OR (status <> 'sending' AND lease_token IS NULL AND lease_until IS NULL)", name="ck_port_notification_lease"),
    )

    id: Mapped[int] = mapped_column(BigInteger, primary_key=True)
    incident_id: Mapped[int] = mapped_column(BigInteger, ForeignKey("port_incidents.id", ondelete="RESTRICT"))
    event: Mapped[str] = mapped_column(String(16))
    message: Mapped[str] = mapped_column(String(1024))
    status: Mapped[str] = mapped_column(String(16), default="pending")
    attempts: Mapped[int] = mapped_column(default=0)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True))
    next_attempt_at: Mapped[datetime] = mapped_column(DateTime(timezone=True))
    lease_token: Mapped[UUID | None] = mapped_column(Uuid(as_uuid=True))
    lease_until: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    sent_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
