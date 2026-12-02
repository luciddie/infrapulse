"""Add reusable network discovery profiles."""
from alembic import op
import sqlalchemy as sa

revision = "ab920bf341cd"
down_revision = "af13d10c982a"
branch_labels = None
depends_on = None


def upgrade():
    op.create_table(
        "network_profiles",
        sa.Column("id", sa.Integer(), primary_key=True),
        sa.Column("name", sa.String(120), nullable=False, unique=True),
        sa.Column("network", sa.String(18), nullable=False),
        sa.Column("interface_ip", sa.String(15), nullable=True),
        sa.Column("description", sa.Text(), nullable=True),
        sa.Column("workers", sa.Integer(), nullable=False),
        sa.Column("resolve_dns", sa.Boolean(), nullable=False),
        sa.Column("created_at", sa.DateTime(timezone=True),
                  server_default=sa.func.now(), nullable=False),
        sa.Column("updated_at", sa.DateTime(timezone=True),
                  server_default=sa.func.now(), nullable=False),
    )


def downgrade():
    op.drop_table("network_profiles")
