"""Add network_agents and agent_jobs tables."""
from alembic import op
import sqlalchemy as sa
from sqlalchemy.dialects import postgresql

revision = "a1b2c3d4e5f6"
down_revision = "f8a9b0c1d2e3"
branch_labels = None
depends_on = None


def upgrade():
    op.create_table(
        "network_agents",
        sa.Column("id", sa.Integer(), primary_key=True),
        sa.Column("agent_uid", sa.Uuid(as_uuid=True), nullable=False, unique=True),
        sa.Column("name", sa.String(120), nullable=False, unique=True),
        sa.Column("hostname", sa.String(255), nullable=True),
        sa.Column("platform", sa.String(32), nullable=False, server_default="windows"),
        sa.Column("agent_version", sa.String(32), nullable=True),
        sa.Column("token_hash", sa.String(128), nullable=False, unique=True),
        sa.Column("status", sa.String(24), nullable=False, server_default="offline"),
        sa.Column("allowed_cidrs", sa.String(512), nullable=False, server_default="192.168.0.0/20"),
        sa.Column("interfaces_json", postgresql.JSONB(), nullable=True),
        sa.Column("active_interface_json", postgresql.JSONB(), nullable=True),
        sa.Column("capabilities_json", postgresql.JSONB(), nullable=True),
        sa.Column("last_heartbeat_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False, server_default=sa.func.now()),
        sa.Column("updated_at", sa.DateTime(timezone=True), nullable=False, server_default=sa.func.now()),
        sa.CheckConstraint("status IN ('online', 'offline', 'disabled')", name="ck_network_agent_status"),
    )

    op.create_table(
        "agent_jobs",
        sa.Column("id", sa.Integer(), primary_key=True),
        sa.Column("job_uid", sa.Uuid(as_uuid=True), nullable=False, unique=True),
        sa.Column(
            "agent_id",
            sa.Integer(),
            sa.ForeignKey("network_agents.id", ondelete="CASCADE"),
            nullable=False,
        ),
        sa.Column("job_type", sa.String(32), nullable=False, server_default="scan_segmented"),
        sa.Column("target_cidr", sa.String(64), nullable=False),
        sa.Column("interface_ip", sa.String(64), nullable=True),
        sa.Column("workers", sa.Integer(), nullable=False, server_default="4"),
        sa.Column("resolve_dns", sa.Boolean(), nullable=False, server_default=sa.true()),
        sa.Column("segment_prefix", sa.Integer(), nullable=True),
        sa.Column("status", sa.String(24), nullable=False, server_default="queued"),
        sa.Column("cancel_requested", sa.Boolean(), nullable=False, server_default=sa.false()),
        sa.Column("progress_done", sa.Integer(), nullable=False, server_default="0"),
        sa.Column("progress_total", sa.Integer(), nullable=False, server_default="0"),
        sa.Column("progress_percent", sa.Float(), nullable=False, server_default="0"),
        sa.Column("current_segment", sa.String(64), nullable=True),
        sa.Column("completed_segments_json", postgresql.JSONB(), nullable=True),
        sa.Column("result_summary_json", postgresql.JSONB(), nullable=True),
        sa.Column("error_message", sa.Text(), nullable=True),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False, server_default=sa.func.now()),
        sa.Column("started_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("completed_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("updated_at", sa.DateTime(timezone=True), nullable=False, server_default=sa.func.now()),
        sa.CheckConstraint(
            "job_type IN ('scan_cidr', 'scan_segmented', 'arp_refresh', 'ping_batch')",
            name="ck_agent_job_type",
        ),
        sa.CheckConstraint(
            "status IN ('queued', 'running', 'completed', 'cancelled', 'failed')",
            name="ck_agent_job_status",
        ),
        sa.CheckConstraint("workers >= 1 AND workers <= 16", name="ck_agent_job_workers"),
    )
    op.create_index(
        "ix_agent_jobs_agent_status_created",
        "agent_jobs",
        ["agent_id", "status", "created_at"],
    )


def downgrade():
    op.drop_index("ix_agent_jobs_agent_status_created", table_name="agent_jobs")
    op.drop_table("agent_jobs")
    op.drop_table("network_agents")
