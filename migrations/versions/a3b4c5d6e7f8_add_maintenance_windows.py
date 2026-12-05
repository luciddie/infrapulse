"""Add maintenance windows and immutable target membership."""
from alembic import op
import sqlalchemy as sa

revision = "a3b4c5d6e7f8"
down_revision = "f2a3b4c5d6e7"
branch_labels = None
depends_on = None


def upgrade():
    op.create_table(
        "maintenance_windows",
        sa.Column("window_uid", sa.Uuid(as_uuid=True), primary_key=True),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("starts_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("ends_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("cancelled_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("reason", sa.String(255), nullable=False),
        sa.Column("target_type", sa.String(16), nullable=False),
        sa.Column("source_group_id", sa.Integer(), nullable=True),
        sa.Column("source_group_name", sa.String(80), nullable=True),
        sa.CheckConstraint("starts_at >= created_at AND ends_at > starts_at AND ends_at <= starts_at + interval '7 days' AND starts_at <= created_at + interval '90 days'", name="ck_maintenance_window_interval"),
        sa.CheckConstraint("cancelled_at IS NULL OR (cancelled_at >= created_at AND cancelled_at < ends_at)", name="ck_maintenance_window_cancel"),
        sa.CheckConstraint("length(btrim(reason)) BETWEEN 1 AND 255", name="ck_maintenance_window_reason"),
        sa.CheckConstraint("(target_type = 'device' AND source_group_id IS NULL AND source_group_name IS NULL) OR (target_type = 'group' AND source_group_id IS NOT NULL AND source_group_id > 0 AND source_group_name IS NOT NULL)", name="ck_maintenance_window_scope"),
    )
    op.create_index("ix_maintenance_window_interval", "maintenance_windows", ["starts_at", "ends_at"])
    op.create_table(
        "maintenance_targets",
        sa.Column("window_uid", sa.Uuid(as_uuid=True),
                  sa.ForeignKey("maintenance_windows.window_uid", ondelete="CASCADE"), primary_key=True),
        sa.Column("device_uid", sa.Uuid(as_uuid=True), primary_key=True),
    )
    op.create_index("ix_maintenance_target_device", "maintenance_targets", ["device_uid", "window_uid"])


def downgrade():
    op.drop_table("maintenance_targets")
    op.drop_table("maintenance_windows")
