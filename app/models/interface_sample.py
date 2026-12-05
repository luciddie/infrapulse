"""Historical interface observations, with exact unsigned counter storage."""
from datetime import datetime
from decimal import Decimal

from sqlalchemy import BigInteger, CheckConstraint, DateTime, ForeignKey, Index, Numeric, String, UniqueConstraint
from sqlalchemy.orm import Mapped, mapped_column

from app.database import Base


class InterfaceSample(Base):
    __tablename__ = "interface_samples"
    __table_args__ = (
        Index("ix_interface_samples_retention_age", "collected_at", "id"),
        UniqueConstraint("interface_id", "collected_at", name="uq_interface_sample_time"),
        CheckConstraint("rx_bytes BETWEEN 0 AND 18446744073709551615", name="ck_sample_rx_bytes"),
        CheckConstraint("tx_bytes BETWEEN 0 AND 18446744073709551615", name="ck_sample_tx_bytes"),
        CheckConstraint("rx_errors BETWEEN 0 AND 18446744073709551615", name="ck_sample_rx_errors"),
        CheckConstraint("tx_errors BETWEEN 0 AND 18446744073709551615", name="ck_sample_tx_errors"),
        CheckConstraint("rx_discards BETWEEN 0 AND 18446744073709551615", name="ck_sample_rx_discards"),
        CheckConstraint("tx_discards BETWEEN 0 AND 18446744073709551615", name="ck_sample_tx_discards"),
        CheckConstraint("speed_bps >= 0", name="ck_sample_speed"),
        CheckConstraint("uptime_ticks BETWEEN 0 AND 4294967295", name="ck_sample_uptime"),
        CheckConstraint("counter_discontinuity BETWEEN 0 AND 4294967295", name="ck_sample_discontinuity"),
    )

    id: Mapped[int] = mapped_column(BigInteger, primary_key=True)
    interface_id: Mapped[int] = mapped_column(BigInteger, ForeignKey("network_interfaces.id", ondelete="CASCADE"))
    collected_at: Mapped[datetime] = mapped_column(DateTime(timezone=True))
    admin_status: Mapped[str] = mapped_column(String(20))
    oper_status: Mapped[str] = mapped_column(String(20))
    interface_name: Mapped[str] = mapped_column(String(255))
    mac_address: Mapped[str | None] = mapped_column(String(17))
    speed_bps: Mapped[int | None] = mapped_column(BigInteger)
    rx_bytes: Mapped[Decimal | None] = mapped_column(Numeric(20, 0))
    tx_bytes: Mapped[Decimal | None] = mapped_column(Numeric(20, 0))
    rx_errors: Mapped[Decimal | None] = mapped_column(Numeric(20, 0))
    tx_errors: Mapped[Decimal | None] = mapped_column(Numeric(20, 0))
    rx_discards: Mapped[Decimal | None] = mapped_column(Numeric(20, 0))
    tx_discards: Mapped[Decimal | None] = mapped_column(Numeric(20, 0))
    uptime_ticks: Mapped[int | None] = mapped_column(BigInteger)
    counter_discontinuity: Mapped[int | None] = mapped_column(BigInteger)
