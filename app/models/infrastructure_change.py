"""Unified Infrastructure Change Stream model."""

from datetime import datetime
from uuid import UUID, uuid4

from sqlalchemy import CheckConstraint, DateTime, ForeignKey, Index, String, Uuid, func
from sqlalchemy.dialects.postgresql import JSONB
from sqlalchemy.orm import Mapped, mapped_column

from app.database import Base


class InfrastructureChange(Base):
    __tablename__ = "infrastructure_changes"
    __table_args__ = (
        CheckConstraint(
            "category IN ('device_lifecycle', 'ip_mac_change', 'topology_link', 'config_change', 'flapping', 'incident')",
            name="ck_infra_changes_category",
        ),
        CheckConstraint(
            "severity IN ('info', 'warning', 'critical')",
            name="ck_infra_changes_severity",
        ),
        Index("ix_infra_changes_site_created", "site_id", "created_at"),
        Index("ix_infra_changes_device_created", "device_id", "created_at"),
        Index("ix_infra_changes_category_severity", "category", "severity"),
    )

    id: Mapped[int] = mapped_column(primary_key=True, autoincrement=True)
    change_uid: Mapped[UUID] = mapped_column(
        Uuid(as_uuid=True), unique=True, nullable=False, default=uuid4
    )
    site_id: Mapped[int | None] = mapped_column(
        ForeignKey("sites.id", ondelete="SET NULL"), nullable=True, index=True
    )
    device_id: Mapped[int | None] = mapped_column(
        ForeignKey("devices.id", ondelete="CASCADE"), nullable=True, index=True
    )
    category: Mapped[str] = mapped_column(String(32), nullable=False, index=True)
    event_type: Mapped[str] = mapped_column(String(64), nullable=False, index=True)
    severity: Mapped[str] = mapped_column(
        String(16), nullable=False, default="info", server_default="info", index=True
    )
    source: Mapped[str] = mapped_column(String(64), nullable=False)
    summary: Mapped[str] = mapped_column(String(255), nullable=False)
    details: Mapped[dict] = mapped_column(JSONB, nullable=False, default=dict)
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), nullable=False, server_default=func.now(), index=True
    )
