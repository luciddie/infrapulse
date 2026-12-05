"""Record terminal suppression decisions without notification contents."""
from alembic import op
import sqlalchemy as sa

revision = "b4c5d6e7f8a9"
down_revision = "a3b4c5d6e7f8"
branch_labels = None
depends_on = None


def upgrade():
    op.create_table(
        "maintenance_suppressions",
        sa.Column("suppression_uid", sa.Uuid(as_uuid=True), primary_key=True),
        sa.Column("window_uid", sa.Uuid(as_uuid=True), sa.ForeignKey("maintenance_windows.window_uid", ondelete="RESTRICT"), nullable=False),
        sa.Column("device_uid", sa.Uuid(as_uuid=True), nullable=False),
        sa.Column("event_kind", sa.String(32), nullable=False),
        sa.Column("event_ref", sa.String(64), nullable=False),
        sa.Column("event_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("decided_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("matched_at", sa.String(16), nullable=False),
        sa.UniqueConstraint("event_kind", "event_ref", "device_uid", name="uq_maintenance_suppression_event"),
        sa.CheckConstraint("event_kind IN ('device', 'service', 'port_open', 'port_resolved', 'configuration_drift')", name="ck_maintenance_suppression_kind"),
        sa.CheckConstraint("event_at <= decided_at", name="ck_maintenance_suppression_time"),
        sa.CheckConstraint("matched_at IN ('event', 'delivery')", name="ck_maintenance_suppression_match"),
    )
    op.create_index("ix_maintenance_suppression_decided", "maintenance_suppressions", ["decided_at", "suppression_uid"])
    op.create_index("ix_maintenance_suppression_window", "maintenance_suppressions", ["window_uid"])


def downgrade():
    op.drop_table("maintenance_suppressions")
