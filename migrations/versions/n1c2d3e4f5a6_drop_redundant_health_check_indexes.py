"""Drop redundant single-column indexes on health_checks covered by composite indexes."""

from alembic import op

revision = "n1c2d3e4f5a6"
down_revision = "m0b1c2d3e4f5"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.drop_index("ix_health_checks_device_id", table_name="health_checks", if_exists=True)
    op.drop_index("ix_health_checks_checked_at", table_name="health_checks", if_exists=True)


def downgrade() -> None:
    op.create_index("ix_health_checks_checked_at", "health_checks", ["checked_at"], unique=False, if_not_exists=True)
    op.create_index("ix_health_checks_device_id", "health_checks", ["device_id"], unique=False, if_not_exists=True)
