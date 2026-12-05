"""Read-only network collection observations; no credentials."""
from datetime import datetime

from sqlalchemy import (
    BigInteger, CheckConstraint, DateTime, ForeignKey, Index,
    String, UniqueConstraint, func,
)
from sqlalchemy.orm import Mapped, mapped_column

from app.database import Base


class NetworkInterface(Base):
    __tablename__ = "network_interfaces"
    __table_args__ = (
        UniqueConstraint("device_id", "collector", "interface_key", name="uq_network_interface_identity"),
        CheckConstraint("speed_bps IS NULL OR speed_bps >= 0", name="ck_network_interface_speed"),
    )

    id: Mapped[int] = mapped_column(BigInteger, primary_key=True)
    device_id: Mapped[int] = mapped_column(ForeignKey("devices.id", ondelete="CASCADE"))
    collector: Mapped[str] = mapped_column(String(32))
    interface_key: Mapped[str] = mapped_column(String(128))
    name: Mapped[str] = mapped_column(String(255))
    description: Mapped[str | None] = mapped_column(String(512))
    mac_address: Mapped[str | None] = mapped_column(String(17))
    admin_status: Mapped[str] = mapped_column(String(20))
    oper_status: Mapped[str] = mapped_column(String(20))
    speed_bps: Mapped[int | None] = mapped_column(BigInteger)
    first_seen: Mapped[datetime] = mapped_column(DateTime(timezone=True), server_default=func.now())
    last_seen: Mapped[datetime] = mapped_column(DateTime(timezone=True), server_default=func.now())


class NeighborObservation(Base):
    __tablename__ = "neighbor_observations"
    __table_args__ = (
        UniqueConstraint("local_interface_id", "protocol", "remote_chassis_id", "remote_port_id", name="uq_neighbor_evidence"),
        Index("ix_neighbor_remote_device", "remote_device_id"),
        Index("ix_neighbor_expiry", "expires_at"),
    )

    id: Mapped[int] = mapped_column(BigInteger, primary_key=True)
    local_interface_id: Mapped[int] = mapped_column(BigInteger, ForeignKey("network_interfaces.id", ondelete="CASCADE"))
    protocol: Mapped[str] = mapped_column(String(32))
    remote_chassis_id: Mapped[str] = mapped_column(String(255))
    remote_port_id: Mapped[str] = mapped_column(String(255))
    remote_system_name: Mapped[str | None] = mapped_column(String(255))
    remote_management_address: Mapped[str | None] = mapped_column(String(45))
    remote_device_id: Mapped[int | None] = mapped_column(ForeignKey("devices.id", ondelete="SET NULL"))
    first_seen: Mapped[datetime] = mapped_column(DateTime(timezone=True), server_default=func.now())
    last_seen: Mapped[datetime] = mapped_column(DateTime(timezone=True), server_default=func.now())
    expires_at: Mapped[datetime] = mapped_column(DateTime(timezone=True))


class CollectionRun(Base):
    __tablename__ = "collection_runs"
    __table_args__ = (
        Index("ix_collection_runs_retention_subject", "device_id", "finished_at", "id"),
        Index("ix_collection_runs_retention_age", "finished_at", "id"),
        Index("ix_collection_runs_device_id_id", "device_id", "id"),
        CheckConstraint("outcome IN ('success', 'partial', 'error')", name="ck_collection_run_outcome"),
        CheckConstraint("finished_at >= started_at", name="ck_collection_run_time"),
    )

    id: Mapped[int] = mapped_column(BigInteger, primary_key=True)
    device_id: Mapped[int] = mapped_column(ForeignKey("devices.id", ondelete="CASCADE"))
    collector: Mapped[str] = mapped_column(String(32))
    started_at: Mapped[datetime] = mapped_column(DateTime(timezone=True))
    finished_at: Mapped[datetime] = mapped_column(DateTime(timezone=True))
    outcome: Mapped[str] = mapped_column(String(16))
    error_code: Mapped[str | None] = mapped_column(String(64))
