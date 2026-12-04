"""Add historical interface samples.

Revision ID: f6a7b8c9d0e1
Revises: e5f6a7b8c9d0
"""
from alembic import op
import sqlalchemy as sa

revision = "f6a7b8c9d0e1"
down_revision = "e5f6a7b8c9d0"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.create_table(
        "interface_samples",
        sa.Column("id", sa.BigInteger(), primary_key=True),
        sa.Column("interface_id", sa.BigInteger(), sa.ForeignKey("network_interfaces.id", ondelete="CASCADE"), nullable=False),
        sa.Column("collected_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("admin_status", sa.String(20), nullable=False),
        sa.Column("oper_status", sa.String(20), nullable=False),
        sa.Column("interface_name", sa.String(255), nullable=False),
        sa.Column("mac_address", sa.String(17)),
        sa.Column("speed_bps", sa.BigInteger()),
        sa.Column("rx_bytes", sa.Numeric(20, 0)),
        sa.Column("tx_bytes", sa.Numeric(20, 0)),
        sa.Column("rx_errors", sa.Numeric(20, 0)),
        sa.Column("tx_errors", sa.Numeric(20, 0)),
        sa.Column("rx_discards", sa.Numeric(20, 0)),
        sa.Column("tx_discards", sa.Numeric(20, 0)),
        sa.Column("uptime_ticks", sa.BigInteger()),
        sa.Column("counter_discontinuity", sa.BigInteger()),
        sa.UniqueConstraint("interface_id", "collected_at", name="uq_interface_sample_time"),
        sa.CheckConstraint("rx_bytes BETWEEN 0 AND 18446744073709551615", name="ck_sample_rx_bytes"),
        sa.CheckConstraint("tx_bytes BETWEEN 0 AND 18446744073709551615", name="ck_sample_tx_bytes"),
        sa.CheckConstraint("rx_errors BETWEEN 0 AND 18446744073709551615", name="ck_sample_rx_errors"),
        sa.CheckConstraint("tx_errors BETWEEN 0 AND 18446744073709551615", name="ck_sample_tx_errors"),
        sa.CheckConstraint("rx_discards BETWEEN 0 AND 18446744073709551615", name="ck_sample_rx_discards"),
        sa.CheckConstraint("tx_discards BETWEEN 0 AND 18446744073709551615", name="ck_sample_tx_discards"),
        sa.CheckConstraint("speed_bps >= 0", name="ck_sample_speed"),
        sa.CheckConstraint("uptime_ticks BETWEEN 0 AND 4294967295", name="ck_sample_uptime"),
        sa.CheckConstraint("counter_discontinuity BETWEEN 0 AND 4294967295", name="ck_sample_discontinuity"),
    )


def downgrade() -> None:
    op.drop_table("interface_samples")
