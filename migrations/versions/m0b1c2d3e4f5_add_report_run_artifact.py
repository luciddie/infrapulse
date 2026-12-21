"""Store generated report artifacts for scheduled and manual runs."""

from alembic import op
import sqlalchemy as sa

revision = "m0b1c2d3e4f5"
down_revision = "l9a0b1c2d3e4"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.add_column("report_runs", sa.Column("artifact", sa.LargeBinary(), nullable=True))


def downgrade() -> None:
    op.drop_column("report_runs", "artifact")
