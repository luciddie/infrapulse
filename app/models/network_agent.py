from datetime import datetime, timezone
from uuid import UUID, uuid4

from sqlalchemy import (
    Boolean,
    CheckConstraint,
    DateTime,
    Float,
    ForeignKey,
    Index,
    Integer,
    String,
    Text,
    Uuid,
)
from sqlalchemy.dialects.postgresql import JSONB
from sqlalchemy.orm import Mapped, mapped_column

from app.database import Base


class NetworkAgent(Base):
    __tablename__ = "network_agents"
    __table_args__ = (
        CheckConstraint(
            "status IN ('online', 'offline', 'disabled')",
            name="ck_network_agent_status",
        ),
    )

    id: Mapped[int] = mapped_column(primary_key=True)
    agent_uid: Mapped[UUID] = mapped_column(
        Uuid(as_uuid=True), unique=True, nullable=False, default=uuid4
    )
    name: Mapped[str] = mapped_column(String(120), unique=True, nullable=False)
    hostname: Mapped[str | None] = mapped_column(String(255), nullable=True)
    platform: Mapped[str] = mapped_column(String(32), nullable=False, default="windows")
    agent_version: Mapped[str | None] = mapped_column(String(32), nullable=True)
    token_hash: Mapped[str] = mapped_column(String(128), unique=True, nullable=False)
    status: Mapped[str] = mapped_column(String(24), nullable=False, default="offline")
    site_id: Mapped[int | None] = mapped_column(
        ForeignKey("sites.id", ondelete="SET NULL"), nullable=True, index=True
    )
    allowed_cidrs: Mapped[str] = mapped_column(
        String(512), nullable=False, default="192.168.0.0/20"
    )
    interfaces_json: Mapped[list | None] = mapped_column(JSONB, nullable=True)
    active_interface_json: Mapped[dict | None] = mapped_column(JSONB, nullable=True)
    capabilities_json: Mapped[dict | None] = mapped_column(JSONB, nullable=True)
    last_heartbeat_at: Mapped[datetime | None] = mapped_column(
        DateTime(timezone=True), nullable=True
    )
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True),
        nullable=False,
        default=lambda: datetime.now(timezone.utc),
    )
    updated_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True),
        nullable=False,
        default=lambda: datetime.now(timezone.utc),
        onupdate=lambda: datetime.now(timezone.utc),
    )


class AgentJob(Base):
    __tablename__ = "agent_jobs"
    __table_args__ = (
        CheckConstraint(
            "job_type IN ('scan_cidr', 'scan_segmented', 'arp_refresh', 'ping_batch', 'collector_collect')",
            name="ck_agent_job_type",
        ),
        CheckConstraint(
            "status IN ('queued', 'running', 'completed', 'cancelled', 'failed')",
            name="ck_agent_job_status",
        ),
        CheckConstraint("workers >= 1 AND workers <= 16", name="ck_agent_job_workers"),
        CheckConstraint("max_attempts >= 1 AND max_attempts <= 10", name="ck_agent_job_max_attempts"),
        CheckConstraint("execution_timeout >= 5 AND execution_timeout <= 3600", name="ck_agent_job_timeout"),
        Index("ix_agent_jobs_agent_status_created", "agent_id", "status", "created_at"),
        Index("ix_agent_jobs_status_lease_expires", "status", "lease_expires_at"),
        Index("ix_agent_jobs_agent_status_retry", "agent_id", "status", "next_retry_at"),
    )

    id: Mapped[int] = mapped_column(primary_key=True)
    job_uid: Mapped[UUID] = mapped_column(
        Uuid(as_uuid=True), unique=True, nullable=False, default=uuid4
    )
    agent_id: Mapped[int] = mapped_column(
        ForeignKey("network_agents.id", ondelete="CASCADE"), nullable=False
    )
    job_type: Mapped[str] = mapped_column(String(32), nullable=False, default="scan_segmented")
    target_cidr: Mapped[str] = mapped_column(String(64), nullable=False)
    interface_ip: Mapped[str | None] = mapped_column(String(64), nullable=True)
    workers: Mapped[int] = mapped_column(Integer, nullable=False, default=4)
    resolve_dns: Mapped[bool] = mapped_column(Boolean, nullable=False, default=True)
    segment_prefix: Mapped[int | None] = mapped_column(Integer, nullable=True)
    status: Mapped[str] = mapped_column(String(24), nullable=False, default="queued")
    lease_token: Mapped[str | None] = mapped_column(String(64), nullable=True)
    attempt_count: Mapped[int] = mapped_column(Integer, nullable=False, default=0)
    max_attempts: Mapped[int] = mapped_column(Integer, nullable=False, default=3)
    execution_timeout: Mapped[int] = mapped_column(Integer, nullable=False, default=45)
    lease_expires_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    last_progress_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    next_retry_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    failure_reason: Mapped[str | None] = mapped_column(String(120), nullable=True)
    policy_id: Mapped[int | None] = mapped_column(Integer, nullable=True)
    connection_id: Mapped[int | None] = mapped_column(Integer, nullable=True)
    cancel_requested: Mapped[bool] = mapped_column(Boolean, nullable=False, default=False)
    progress_done: Mapped[int] = mapped_column(Integer, nullable=False, default=0)
    progress_total: Mapped[int] = mapped_column(Integer, nullable=False, default=0)
    progress_percent: Mapped[float] = mapped_column(Float, nullable=False, default=0.0)
    current_segment: Mapped[str | None] = mapped_column(String(64), nullable=True)
    completed_segments_json: Mapped[list | None] = mapped_column(JSONB, nullable=True)
    result_summary_json: Mapped[dict | None] = mapped_column(JSONB, nullable=True)
    error_message: Mapped[str | None] = mapped_column(Text, nullable=True)
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True),
        nullable=False,
        default=lambda: datetime.now(timezone.utc),
    )
    started_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    completed_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    updated_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True),
        nullable=False,
        default=lambda: datetime.now(timezone.utc),
        onupdate=lambda: datetime.now(timezone.utc),
    )


class IntegrationSnapshot(Base):
    __tablename__ = "integration_snapshots"

    key: Mapped[str] = mapped_column(String(64), primary_key=True)
    payload_json: Mapped[dict] = mapped_column(JSONB, nullable=False, default=dict)
    updated_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True),
        nullable=False,
        default=lambda: datetime.now(timezone.utc),
        onupdate=lambda: datetime.now(timezone.utc),
    )
