"""Add suppressed status to port notification delivery."""
from alembic import op

revision = "c5d6e7f8a9b0"
down_revision = "b4c5d6e7f8a9"
branch_labels = None
depends_on = None


def upgrade():
    op.drop_constraint("ck_port_notification_status", "port_notifications", type_="check")
    op.create_check_constraint("ck_port_notification_status", "port_notifications",
        "status IN ('pending', 'sending', 'sent', 'failed', 'expired', 'suppressed')")


def downgrade():
    # Never replay a suppressed notification after downgrade.
    op.execute("UPDATE port_notifications SET status = 'expired' WHERE status = 'suppressed'")
    op.drop_constraint("ck_port_notification_status", "port_notifications", type_="check")
    op.create_check_constraint("ck_port_notification_status", "port_notifications",
        "status IN ('pending', 'sending', 'sent', 'failed', 'expired')")
