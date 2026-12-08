from datetime import datetime, timezone

from sqlalchemy import (
    CheckConstraint,
    DateTime,
    ForeignKey,
    Index,
    String,
    Text,
    UniqueConstraint,
)
from sqlalchemy.orm import Mapped, mapped_column

from app.database import Base


class HotelRoom(Base):
    __tablename__ = "hotel_rooms"
    __table_args__ = (
        UniqueConstraint("building", "room_number", name="uq_hotel_room_building_number"),
    )

    id: Mapped[int] = mapped_column(primary_key=True)
    hotel_name: Mapped[str] = mapped_column(String(120), nullable=False, default="Cosmos Stay")
    building: Mapped[str] = mapped_column(String(80), nullable=False, default="Main")
    section: Mapped[str | None] = mapped_column(String(80), nullable=True)
    floor: Mapped[str] = mapped_column(String(40), nullable=False, default="1")
    room_number: Mapped[str] = mapped_column(String(40), nullable=False, index=True)
    zone: Mapped[str | None] = mapped_column(String(120), nullable=True)
    notes: Mapped[str | None] = mapped_column(Text, nullable=True)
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


class HotelRoomAssignment(Base):
    __tablename__ = "hotel_room_assignments"
    __table_args__ = (
        CheckConstraint(
            "role IN ('tv', 'ip_phone', 'access_point', 'iot', 'switch', 'other')",
            name="ck_hotel_assignment_role",
        ),
        Index("ix_hotel_assignments_mac", "mac_address"),
        Index("ix_hotel_assignments_room", "room_id"),
    )

    id: Mapped[int] = mapped_column(primary_key=True)
    room_id: Mapped[int] = mapped_column(
        ForeignKey("hotel_rooms.id", ondelete="CASCADE"), nullable=False
    )
    device_id: Mapped[int | None] = mapped_column(
        ForeignKey("devices.id", ondelete="SET NULL"), nullable=True
    )
    mac_address: Mapped[str | None] = mapped_column(String(17), nullable=True)
    role: Mapped[str] = mapped_column(String(32), nullable=False, default="other")
    switch_ip: Mapped[str | None] = mapped_column(String(45), nullable=True)
    switch_port: Mapped[str | None] = mapped_column(String(64), nullable=True)
    source: Mapped[str] = mapped_column(String(32), nullable=False, default="manual")
    notes: Mapped[str | None] = mapped_column(Text, nullable=True)
    verified_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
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
