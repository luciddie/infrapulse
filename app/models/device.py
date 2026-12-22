from datetime import datetime
from uuid import UUID, uuid4

from sqlalchemy import Boolean, Float, ForeignKey, Index, String, DateTime, Text, Uuid, func, text
from sqlalchemy.orm import Mapped, mapped_column

from app.database import Base


class Device(Base):
    __tablename__ = "devices"
    __table_args__ = (
        Index(
            "uq_devices_site_ip",
            text("COALESCE(site_id, 0)"),
            "ip_address",
            unique=True,
        ),
    )

    id: Mapped[int] = mapped_column(
        primary_key=True,
        autoincrement=True
    )

    device_uid: Mapped[UUID] = mapped_column(
        Uuid(as_uuid=True),
        unique=True,
        index=True,
        default=uuid4,
        server_default=func.gen_random_uuid()
    )

    ip_address: Mapped[str] = mapped_column(
        String(45),
        index=True
    )

    site_id: Mapped[int | None] = mapped_column(
        ForeignKey("sites.id", ondelete="SET NULL"),
        nullable=True,
        index=True,
    )

    mac_address: Mapped[str | None] = mapped_column(
        String(17),
        index=True
    )

    hostname: Mapped[str | None] = mapped_column(
        String(255)
    )

    vendor: Mapped[str | None] = mapped_column(
        String(255)
    )

    # Operator-managed inventory; discovery must not overwrite these fields.
    display_name: Mapped[str | None] = mapped_column(String(255))
    category: Mapped[str | None] = mapped_column(String(80))
    site: Mapped[str | None] = mapped_column(String(120))
    location: Mapped[str | None] = mapped_column(String(255))
    floor: Mapped[str | None] = mapped_column(String(40))
    zone: Mapped[str | None] = mapped_column(String(120))
    asset_tag: Mapped[str | None] = mapped_column(String(120))
    notes: Mapped[str | None] = mapped_column(Text)

    device_model: Mapped[str | None] = mapped_column(String(120))
    classification_confidence: Mapped[float | None] = mapped_column(Float)
    classification_source: Mapped[str | None] = mapped_column(String(40))
    classification_manual: Mapped[bool] = mapped_column(
        Boolean, nullable=False, default=False, server_default="false"
    )

    status: Mapped[str] = mapped_column(
        String(20),
        default="unknown"
    )

    first_seen: Mapped[datetime] = mapped_column(
        DateTime(timezone=True),
        server_default=func.now()
    )

    last_seen: Mapped[datetime] = mapped_column(
        DateTime(timezone=True),
        server_default=func.now()
    )

    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True),
        server_default=func.now()
    )

    updated_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True),
        server_default=func.now(),
        onupdate=func.now()
    )
