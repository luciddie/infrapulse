"""Explicitly saved, versioned diagnostic snapshots."""
from datetime import datetime
from uuid import UUID, uuid4

from sqlalchemy import CheckConstraint, DateTime, Index, Integer, String, Uuid, func
from sqlalchemy.dialects.postgresql import JSONB
from sqlalchemy.orm import Mapped, mapped_column

from app.database import Base


class DiagnosticRun(Base):
    __tablename__ = "diagnostic_runs"
    __table_args__ = (
        CheckConstraint("kind IN ('passive', 'active', 'correlation')",
                        name="ck_diagnostic_run_kind"),
        CheckConstraint("schema_version >= 1", name="ck_diagnostic_run_version"),
        CheckConstraint("jsonb_typeof(result) = 'object'",
                        name="ck_diagnostic_run_result"),
        CheckConstraint("observed_at <= created_at", name="ck_diagnostic_run_time"),
        Index("ix_diagnostic_runs_device_created", "device_uid", "created_at", "run_uid"),
        Index("ix_diagnostic_runs_device_kind_created", "device_uid", "kind", "created_at", "run_uid"),
        Index("ix_diagnostic_runs_created", "created_at", "run_uid"),
    )

    run_uid: Mapped[UUID] = mapped_column(Uuid(as_uuid=True), primary_key=True, default=uuid4)
    # Historical identity is retained independently of current inventory.
    device_uid: Mapped[UUID] = mapped_column(Uuid(as_uuid=True))
    kind: Mapped[str] = mapped_column(String(16))
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), server_default=func.now())
    observed_at: Mapped[datetime] = mapped_column(DateTime(timezone=True))
    schema_version: Mapped[int] = mapped_column(Integer, default=1)
    result: Mapped[dict] = mapped_column(JSONB)
