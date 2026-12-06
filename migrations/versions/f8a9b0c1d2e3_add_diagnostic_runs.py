"""Add versioned diagnostic history."""
from alembic import op
import sqlalchemy as sa
from sqlalchemy.dialects import postgresql

revision = "f8a9b0c1d2e3"
down_revision = "e7f8a9b0c1d2"
branch_labels = None
depends_on = None


def upgrade():
    op.create_table(
        "diagnostic_runs",
        sa.Column("run_uid", sa.Uuid(as_uuid=True), primary_key=True),
        sa.Column("device_uid", sa.Uuid(as_uuid=True), nullable=False),
        sa.Column("kind", sa.String(16), nullable=False),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False,
                  server_default=sa.func.now()),
        sa.Column("observed_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("schema_version", sa.Integer(), nullable=False),
        sa.Column("result", postgresql.JSONB(), nullable=False),
        sa.CheckConstraint("kind IN ('passive', 'active', 'correlation')",
                           name="ck_diagnostic_run_kind"),
        sa.CheckConstraint("schema_version >= 1", name="ck_diagnostic_run_version"),
        sa.CheckConstraint("jsonb_typeof(result) = 'object'",
                           name="ck_diagnostic_run_result"),
        sa.CheckConstraint("observed_at <= created_at", name="ck_diagnostic_run_time"),
    )
    op.create_index("ix_diagnostic_runs_device_created", "diagnostic_runs",
                    ["device_uid", "created_at", "run_uid"])
    op.create_index("ix_diagnostic_runs_device_kind_created", "diagnostic_runs",
                    ["device_uid", "kind", "created_at", "run_uid"])
    op.create_index("ix_diagnostic_runs_created", "diagnostic_runs",
                    ["created_at", "run_uid"])


def downgrade():
    op.drop_table("diagnostic_runs")
