"""Add durable port notifications."""
from alembic import op
import sqlalchemy as sa

revision = "b8c9d0e1f2a3"
down_revision = "a7b8c9d0e1f2"
branch_labels = None
depends_on = None


def upgrade():
    op.create_table(
        "port_notifications",
        sa.Column("id", sa.BigInteger(), primary_key=True),
        sa.Column("incident_id", sa.BigInteger(), sa.ForeignKey("port_incidents.id", ondelete="RESTRICT"), nullable=False),
        sa.Column("event", sa.String(16), nullable=False),
        sa.Column("message", sa.String(1024), nullable=False),
        sa.Column("status", sa.String(16), nullable=False),
        sa.Column("attempts", sa.Integer(), nullable=False),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("next_attempt_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("lease_token", sa.Uuid(as_uuid=True)),
        sa.Column("lease_until", sa.DateTime(timezone=True)),
        sa.Column("sent_at", sa.DateTime(timezone=True)),
        sa.UniqueConstraint("incident_id", "event", name="uq_port_notification_event"),
        sa.CheckConstraint("event IN ('open', 'resolved')", name="ck_port_notification_event"),
        sa.CheckConstraint("status IN ('pending', 'sending', 'sent', 'failed', 'expired')", name="ck_port_notification_status"),
        sa.CheckConstraint("attempts BETWEEN 0 AND 5", name="ck_port_notification_attempts"),
        sa.CheckConstraint("(status = 'sending' AND lease_token IS NOT NULL AND lease_until IS NOT NULL) OR (status <> 'sending' AND lease_token IS NULL AND lease_until IS NULL)", name="ck_port_notification_lease"),
    )
    op.create_index("ix_port_notification_due", "port_notifications", ["status", "next_attempt_at", "id"])


def downgrade():
    op.drop_table("port_notifications")
