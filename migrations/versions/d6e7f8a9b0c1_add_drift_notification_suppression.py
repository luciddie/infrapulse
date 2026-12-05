"""Add suppressed status to configuration drift notifications."""
from alembic import op

revision = "d6e7f8a9b0c1"
down_revision = "c5d6e7f8a9b0"
branch_labels = None
depends_on = None


def upgrade():
    op.drop_constraint("ck_drift_notification_status", "configuration_drift_notifications", type_="check")
    op.create_check_constraint("ck_drift_notification_status", "configuration_drift_notifications",
        "status IN ('pending', 'sending', 'sent', 'failed', 'expired', 'suppressed')")


def downgrade():
    op.execute("UPDATE configuration_drift_notifications SET status = 'expired' WHERE status = 'suppressed'")
    op.drop_constraint("ck_drift_notification_status", "configuration_drift_notifications", type_="check")
    op.create_check_constraint("ck_drift_notification_status", "configuration_drift_notifications",
        "status IN ('pending', 'sending', 'sent', 'failed', 'expired')")
