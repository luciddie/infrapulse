"""Add schedule_interval_seconds, next_run_at, and mock_mode to integration_connections.

Revision ID: j7e8f9a0b1c2
Revises: i6d7e8f9a0b1
Create Date: 2026-12-21 16:22:00.000000
"""

from typing import Sequence, Union

from alembic import op
import sqlalchemy as sa


revision: str = "j7e8f9a0b1c2"
down_revision: Union[str, Sequence[str], None] = "i6d7e8f9a0b1"
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
    op.add_column("integration_connections", sa.Column("schedule_interval_seconds", sa.Integer(), nullable=True))
    op.add_column("integration_connections", sa.Column("next_run_at", sa.DateTime(timezone=True), nullable=True))
    op.add_column(
        "integration_connections",
        sa.Column("mock_mode", sa.Boolean(), server_default=sa.text("false"), nullable=False),
    )


def downgrade() -> None:
    op.drop_column("integration_connections", "mock_mode")
    op.drop_column("integration_connections", "next_run_at")
    op.drop_column("integration_connections", "schedule_interval_seconds")
