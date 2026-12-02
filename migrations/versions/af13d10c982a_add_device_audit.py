"""Record operator-managed device metadata changes."""

from alembic import op
import sqlalchemy as sa
from sqlalchemy.dialects import postgresql

revision = "af13d10c982a"
down_revision = "9bfce20ab713"
branch_labels = None
depends_on = None


def upgrade():
    op.create_table(
        "device_audit",
        sa.Column("id", sa.BigInteger(), primary_key=True),
        sa.Column("device_id", sa.Integer(), sa.ForeignKey(
            "devices.id", ondelete="CASCADE"), nullable=False),
        sa.Column("action", sa.String(40), nullable=False),
        sa.Column("changes", postgresql.JSONB(), nullable=False),
        sa.Column("created_at", sa.DateTime(timezone=True),
                  server_default=sa.func.now(), nullable=False),
    )
    op.create_index("ix_device_audit_device_id", "device_audit", ["device_id"])


def downgrade():
    op.drop_index("ix_device_audit_device_id", table_name="device_audit")
    op.drop_table("device_audit")
