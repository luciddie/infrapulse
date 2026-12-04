"""Add configuration drift notification delivery state."""
from alembic import op
import sqlalchemy as sa

revision = "e1f2a3b4c5d6"
down_revision = "d0e1f2a3b4c5"
branch_labels = None
depends_on = None


def upgrade():
    op.create_table(
        "configuration_drift_notifications",
        sa.Column("current_archive_uid", sa.Uuid(as_uuid=True), sa.ForeignKey(
            "configuration_diffs.current_archive_uid", ondelete="RESTRICT"), primary_key=True),
        sa.Column("status", sa.String(16), nullable=False),
        sa.Column("attempts", sa.Integer(), nullable=False),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("next_attempt_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("lease_token", sa.Uuid(as_uuid=True)),
        sa.Column("lease_until", sa.DateTime(timezone=True)),
        sa.Column("sent_at", sa.DateTime(timezone=True)),
        sa.CheckConstraint("status IN ('pending', 'sending', 'sent', 'failed', 'expired')", name="ck_drift_notification_status"),
        sa.CheckConstraint("attempts BETWEEN 0 AND 5", name="ck_drift_notification_attempts"),
        sa.CheckConstraint("(status = 'sending' AND lease_token IS NOT NULL AND lease_until IS NOT NULL) OR (status <> 'sending' AND lease_token IS NULL AND lease_until IS NULL)", name="ck_drift_notification_lease"),
        sa.CheckConstraint("(status = 'sent' AND sent_at IS NOT NULL) OR (status <> 'sent' AND sent_at IS NULL)", name="ck_drift_notification_sent"),
    )
    op.create_index("ix_drift_notification_due", "configuration_drift_notifications",
                    ["status", "next_attempt_at", "current_archive_uid"])


def downgrade():
    op.drop_table("configuration_drift_notifications")
