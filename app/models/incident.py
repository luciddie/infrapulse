from datetime import datetime

from sqlalchemy import (
    Boolean,
    String,
    Text,
    DateTime,
    ForeignKey,
    Index,
    text,
    func,
)
from sqlalchemy.orm import Mapped, mapped_column

from app.database import Base


class Incident(Base):
    __tablename__ = "incidents"

    __table_args__ = (
        Index(
            "uq_incidents_open_device",
            "device_id",
            unique=True,
            postgresql_where=text("status = 'open'"),
        ),
    )

    id: Mapped[int] = mapped_column(
        primary_key=True,
        autoincrement=True,
    )

    device_id: Mapped[int] = mapped_column(
        ForeignKey("devices.id", ondelete="CASCADE"),
        index=True,
    )

    site_id: Mapped[int | None] = mapped_column(
        ForeignKey("sites.id", ondelete="SET NULL"),
        nullable=True,
        index=True,
    )

    status: Mapped[str] = mapped_column(
        String(20),
        default="open",
        index=True,
    )

    severity: Mapped[str] = mapped_column(
        String(20),
        default="warning",
        server_default="warning",
    )

    reason: Mapped[str] = mapped_column(
        String(255),
    )

    started_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True),
        server_default=func.now(),
    )

    resolved_at: Mapped[datetime | None] = mapped_column(
        DateTime(timezone=True),
    )

    acknowledged_at: Mapped[datetime | None] = mapped_column(
        DateTime(timezone=True),
    )

    acknowledged_by: Mapped[str | None] = mapped_column(
        String(120),
    )

    operator_notes: Mapped[str | None] = mapped_column(
        Text,
    )

    suppressed_by_maintenance: Mapped[bool] = mapped_column(
        Boolean,
        default=False,
        server_default=text("false"),
    )

    correlation_group: Mapped[str | None] = mapped_column(
        String(120),
    )


class IncidentHistory(Base):
    __tablename__ = "incident_history"

    id: Mapped[int] = mapped_column(
        primary_key=True,
        autoincrement=True,
    )

    incident_id: Mapped[int] = mapped_column(
        ForeignKey("incidents.id", ondelete="CASCADE"),
        index=True,
    )

    action: Mapped[str] = mapped_column(
        String(40),
    )

    actor: Mapped[str | None] = mapped_column(
        String(120),
    )

    details: Mapped[str | None] = mapped_column(
        Text,
    )

    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True),
        server_default=func.now(),
    )
