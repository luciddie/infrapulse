"""Add dashboard_layouts table for customizable Advanced Dashboard.

Revision ID: h5c6d7e8f9a0
Revises: g4b5c6d7e8f9
Create Date: 2026-12-21 15:55:00.000000
"""

from typing import Sequence, Union

from alembic import op
import sqlalchemy as sa


revision: str = "h5c6d7e8f9a0"
down_revision: Union[str, Sequence[str], None] = "g4b5c6d7e8f9"
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
    op.create_table(
        "dashboard_layouts",
        sa.Column("id", sa.Integer(), autoincrement=True, nullable=False),
        sa.Column("owner_key", sa.String(length=120), nullable=False),
        sa.Column("widgets_json", sa.Text(), nullable=False),
        sa.Column(
            "updated_at",
            sa.DateTime(timezone=True),
            server_default=sa.text("now()"),
            nullable=False,
        ),
        sa.PrimaryKeyConstraint("id"),
        sa.UniqueConstraint("owner_key"),
    )
    op.create_index("ix_dashboard_layouts_owner_key", "dashboard_layouts", ["owner_key"], unique=True)


def downgrade() -> None:
    op.drop_index("ix_dashboard_layouts_owner_key", table_name="dashboard_layouts")
    op.drop_table("dashboard_layouts")
