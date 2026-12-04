"""Add topology observation storage.

Revision ID: e5f6a7b8c9d0
Revises: d4e5f6a7b8c9
"""
from alembic import op
import sqlalchemy as sa

revision = "e5f6a7b8c9d0"
down_revision = "d4e5f6a7b8c9"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.create_table(
        "network_interfaces",
        sa.Column("id", sa.BigInteger(), primary_key=True),
        sa.Column("device_id", sa.Integer(), sa.ForeignKey("devices.id", ondelete="CASCADE"), nullable=False),
        sa.Column("collector", sa.String(32), nullable=False),
        sa.Column("interface_key", sa.String(128), nullable=False),
        sa.Column("name", sa.String(255), nullable=False),
        sa.Column("description", sa.String(512)),
        sa.Column("mac_address", sa.String(17)),
        sa.Column("admin_status", sa.String(20), nullable=False),
        sa.Column("oper_status", sa.String(20), nullable=False),
        sa.Column("speed_bps", sa.BigInteger()),
        sa.Column("first_seen", sa.DateTime(timezone=True), server_default=sa.func.now(), nullable=False),
        sa.Column("last_seen", sa.DateTime(timezone=True), server_default=sa.func.now(), nullable=False),
        sa.UniqueConstraint("device_id", "collector", "interface_key", name="uq_network_interface_identity"),
        sa.CheckConstraint("speed_bps IS NULL OR speed_bps >= 0", name="ck_network_interface_speed"),
    )
    op.create_table(
        "neighbor_observations",
        sa.Column("id", sa.BigInteger(), primary_key=True),
        sa.Column("local_interface_id", sa.BigInteger(), sa.ForeignKey("network_interfaces.id", ondelete="CASCADE"), nullable=False),
        sa.Column("protocol", sa.String(32), nullable=False),
        sa.Column("remote_chassis_id", sa.String(255), nullable=False),
        sa.Column("remote_port_id", sa.String(255), nullable=False),
        sa.Column("remote_system_name", sa.String(255)),
        sa.Column("remote_management_address", sa.String(45)),
        sa.Column("remote_device_id", sa.Integer(), sa.ForeignKey("devices.id", ondelete="SET NULL")),
        sa.Column("first_seen", sa.DateTime(timezone=True), server_default=sa.func.now(), nullable=False),
        sa.Column("last_seen", sa.DateTime(timezone=True), server_default=sa.func.now(), nullable=False),
        sa.Column("expires_at", sa.DateTime(timezone=True), nullable=False),
        sa.UniqueConstraint("local_interface_id", "protocol", "remote_chassis_id", "remote_port_id", name="uq_neighbor_evidence"),
    )
    op.create_index("ix_neighbor_remote_device", "neighbor_observations", ["remote_device_id"])
    op.create_index("ix_neighbor_expiry", "neighbor_observations", ["expires_at"])
    op.create_table(
        "collection_runs",
        sa.Column("id", sa.BigInteger(), primary_key=True),
        sa.Column("device_id", sa.Integer(), sa.ForeignKey("devices.id", ondelete="CASCADE"), nullable=False),
        sa.Column("collector", sa.String(32), nullable=False),
        sa.Column("started_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("finished_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("outcome", sa.String(16), nullable=False),
        sa.Column("error_code", sa.String(64)),
        sa.CheckConstraint("outcome IN ('success', 'partial', 'error')", name="ck_collection_run_outcome"),
        sa.CheckConstraint("finished_at >= started_at", name="ck_collection_run_time"),
    )
    op.create_index("ix_collection_runs_device_id_id", "collection_runs", ["device_id", "id"])


def downgrade() -> None:
    op.drop_table("collection_runs")
    op.drop_table("neighbor_observations")
    op.drop_table("network_interfaces")
