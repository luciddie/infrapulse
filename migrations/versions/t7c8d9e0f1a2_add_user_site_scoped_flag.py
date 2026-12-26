"""Add explicit site_scoped flag on users to distinguish global access from empty site scopes."""

from __future__ import annotations

from alembic import op
import sqlalchemy as sa

revision = "t7c8d9e0f1a2"
down_revision = "s6b7c8d9e0f1"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.add_column(
        "users",
        sa.Column("site_scoped", sa.Boolean(), server_default=sa.text("true"), nullable=False),
    )


def downgrade() -> None:
    op.drop_column("users", "site_scoped")
