"""Add config_snapshots_v2 table for Phase 4A Configuration Management v2."""

from __future__ import annotations

from alembic import op
import sqlalchemy as sa
from sqlalchemy.dialects import postgresql

revision = "s6b7c8d9e0f1"
down_revision = "r5a6b7c8d9e0"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.create_table(
        "config_snapshots_v2",
        sa.Column("id", sa.Integer(), autoincrement=True, nullable=False),
        sa.Column("site_id", sa.Integer(), nullable=True),
        sa.Column("device_id", sa.Integer(), nullable=False),
        sa.Column("adapter", sa.String(length=32), nullable=False),
        sa.Column("source", sa.String(length=32), nullable=False),
        sa.Column("sha256", sa.String(length=64), nullable=False),
        sa.Column("version_number", sa.Integer(), nullable=False),
        sa.Column("content_redacted", sa.Text(), nullable=False),
        sa.Column("sections_json", postgresql.JSONB(astext_type=sa.Text()), nullable=False),
        sa.Column("line_count", sa.Integer(), nullable=False),
        sa.Column("captured_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("created_at", sa.DateTime(timezone=True), server_default=sa.text("now()"), nullable=False),
        sa.ForeignKeyConstraint(["device_id"], ["devices.id"], ondelete="CASCADE"),
        sa.ForeignKeyConstraint(["site_id"], ["sites.id"], ondelete="SET NULL"),
        sa.PrimaryKeyConstraint("id"),
    )
    op.create_index("ix_config_snapshots_v2_device_id", "config_snapshots_v2", ["device_id"])
    op.create_index("ix_config_snapshots_v2_site_id", "config_snapshots_v2", ["site_id"])
    op.create_index("ix_config_v2_device_ver", "config_snapshots_v2", ["device_id", "version_number"])
    op.create_index("ix_config_v2_site_sha", "config_snapshots_v2", ["site_id", "sha256"])


def downgrade() -> None:
    op.drop_index("ix_config_v2_site_sha", table_name="config_snapshots_v2")
    op.drop_index("ix_config_v2_device_ver", table_name="config_snapshots_v2")
    op.drop_index("ix_config_snapshots_v2_site_id", table_name="config_snapshots_v2")
    op.drop_index("ix_config_snapshots_v2_device_id", table_name="config_snapshots_v2")
    op.drop_table("config_snapshots_v2")
