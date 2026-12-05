"""Committed retention run metadata; no deleted row contents."""
from datetime import datetime
from uuid import UUID

from sqlalchemy import CheckConstraint, DateTime, Index, Integer, String, Uuid
from sqlalchemy.orm import Mapped, mapped_column

from app.database import Base


class RetentionRun(Base):
    __tablename__ = "retention_runs"
    __table_args__ = (
        Index("ix_retention_runs_finished", "finished_at", "run_uid"),
        Index("ix_retention_runs_dataset_finished", "dataset", "finished_at", "run_uid"),
        CheckConstraint("dataset IN ('health_checks', 'service_checks', 'interface_samples', 'collection_runs', 'device_incidents', 'service_incidents', 'port_incidents', 'configuration_archives', 'backup_attempts', 'maintenance_history')", name="ck_retention_run_dataset"),
        CheckConstraint("finished_at >= started_at AND cutoff_at <= started_at", name="ck_retention_run_time"),
        CheckConstraint("batch_size BETWEEN 1 AND 500 AND deleted_count BETWEEN 0 AND batch_size", name="ck_retention_run_counts"),
        CheckConstraint("(outcome = 'success' AND error_code IS NULL) OR (outcome = 'error' AND deleted_count = 0 AND error_code IS NOT NULL AND error_code IN ('storage', 'timeout', 'lock_conflict', 'capacity', 'unsupported', 'interrupted'))", name="ck_retention_run_outcome"),
    )

    run_uid: Mapped[UUID] = mapped_column(Uuid(as_uuid=True), primary_key=True)
    dataset: Mapped[str] = mapped_column(String(32))
    cutoff_at: Mapped[datetime] = mapped_column(DateTime(timezone=True))
    started_at: Mapped[datetime] = mapped_column(DateTime(timezone=True))
    finished_at: Mapped[datetime] = mapped_column(DateTime(timezone=True))
    batch_size: Mapped[int] = mapped_column(Integer)
    deleted_count: Mapped[int] = mapped_column(Integer)
    outcome: Mapped[str] = mapped_column(String(16))
    error_code: Mapped[str | None] = mapped_column(String(32))
