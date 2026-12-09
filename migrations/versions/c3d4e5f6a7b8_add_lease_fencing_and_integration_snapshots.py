"""Add lease_token fencing on agent_jobs and integration_snapshots table."""
from alembic import op
import sqlalchemy as sa
from sqlalchemy.dialects import postgresql

revision = "c3d4e5f6a7b8"
down_revision = "b2c3d4e5f6a7"
branch_labels = None
depends_on = None


def upgrade():
    op.add_column("agent_jobs", sa.Column("lease_token", sa.String(64), nullable=True))
    op.create_table(
        "integration_snapshots",
        sa.Column("key", sa.String(64), primary_key=True),
        sa.Column("payload_json", postgresql.JSONB(), nullable=False),
        sa.Column("updated_at", sa.DateTime(timezone=True), nullable=False, server_default=sa.func.now()),
    )


def downgrade():
    op.drop_table("integration_snapshots")
    op.drop_column("agent_jobs", "lease_token")
