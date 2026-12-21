"""Add v2.0.0 reliable agent job lifecycle, monitoring_policies, and integration SDK tables."""
from alembic import op
import sqlalchemy as sa
from sqlalchemy.dialects import postgresql

revision = "e2f3a4b5c6d7"
down_revision = "d1e2f3a4b5c6"
branch_labels = None
depends_on = None


def upgrade():
    op.add_column("agent_jobs", sa.Column("attempt_count", sa.Integer(), nullable=False, server_default="0"))
    op.add_column("agent_jobs", sa.Column("max_attempts", sa.Integer(), nullable=False, server_default="3"))
    op.add_column("agent_jobs", sa.Column("execution_timeout", sa.Integer(), nullable=False, server_default="45"))
    op.add_column("agent_jobs", sa.Column("lease_expires_at", sa.DateTime(timezone=True), nullable=True))
    op.add_column("agent_jobs", sa.Column("last_progress_at", sa.DateTime(timezone=True), nullable=True))
    op.add_column("agent_jobs", sa.Column("next_retry_at", sa.DateTime(timezone=True), nullable=True))
    op.add_column("agent_jobs", sa.Column("failure_reason", sa.String(120), nullable=True))
    op.add_column("agent_jobs", sa.Column("policy_id", sa.Integer(), nullable=True))
    op.create_check_constraint(
        "ck_agent_job_max_attempts", "agent_jobs", "max_attempts >= 1 AND max_attempts <= 10"
    )
    op.create_check_constraint(
        "ck_agent_job_timeout", "agent_jobs", "execution_timeout >= 5 AND execution_timeout <= 3600"
    )
    op.create_index("ix_agent_jobs_status_lease_expires", "agent_jobs", ["status", "lease_expires_at"])
    op.create_index("ix_agent_jobs_agent_status_retry", "agent_jobs", ["agent_id", "status", "next_retry_at"])

    op.create_table(
        "monitoring_policies",
        sa.Column("id", sa.Integer(), primary_key=True),
        sa.Column("name", sa.String(120), nullable=False, unique=True),
        sa.Column("enabled", sa.Boolean(), nullable=False, server_default=sa.text("true")),
        sa.Column("paused", sa.Boolean(), nullable=False, server_default=sa.text("false")),
        sa.Column("interval_seconds", sa.Integer(), nullable=False, server_default="60"),
        sa.Column("priority", sa.Integer(), nullable=False, server_default="10"),
        sa.Column("agent_id", sa.Integer(), sa.ForeignKey("network_agents.id", ondelete="CASCADE"), nullable=False),
        sa.Column("device_group_id", sa.Integer(), sa.ForeignKey("device_groups.id", ondelete="SET NULL"), nullable=True),
        sa.Column("device_ids_json", postgresql.JSONB(), nullable=True),
        sa.Column("max_concurrent_jobs", sa.Integer(), nullable=False, server_default="4"),
        sa.Column("timeout_seconds", sa.Integer(), nullable=False, server_default="45"),
        sa.Column("last_run_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("next_run_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("last_success_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("last_error", sa.String(255), nullable=True),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False, server_default=sa.func.now()),
        sa.Column("updated_at", sa.DateTime(timezone=True), nullable=False, server_default=sa.func.now()),
        sa.CheckConstraint("interval_seconds >= 15 AND interval_seconds <= 86400", name="ck_monitoring_policy_interval"),
        sa.CheckConstraint("max_concurrent_jobs >= 1 AND max_concurrent_jobs <= 64", name="ck_monitoring_policy_concurrency"),
        sa.CheckConstraint("timeout_seconds >= 5 AND timeout_seconds <= 600", name="ck_monitoring_policy_timeout"),
    )
    op.create_index("ix_monitoring_policies_enabled_next_run", "monitoring_policies", ["enabled", "paused", "next_run_at"])

    op.create_table(
        "integration_connections",
        sa.Column("id", sa.Integer(), primary_key=True),
        sa.Column("name", sa.String(120), nullable=False, unique=True),
        sa.Column("vendor", sa.String(32), nullable=False),
        sa.Column("host", sa.String(120), nullable=False),
        sa.Column("port", sa.Integer(), nullable=True),
        sa.Column("protocol", sa.String(32), nullable=False, server_default="readonly"),
        sa.Column("enabled", sa.Boolean(), nullable=False, server_default=sa.text("true")),
        sa.Column("credentials_encrypted", sa.Text(), nullable=True),
        sa.Column("config_json", postgresql.JSONB(), nullable=False, server_default=sa.text("'{}'::jsonb")),
        sa.Column("capabilities_json", postgresql.JSONB(), nullable=True),
        sa.Column("retry_max_attempts", sa.Integer(), nullable=False, server_default="3"),
        sa.Column("retry_backoff_seconds", sa.Integer(), nullable=False, server_default="10"),
        sa.Column("freshness_ttl_seconds", sa.Integer(), nullable=False, server_default="300"),
        sa.Column("last_validated_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("last_collected_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("last_error", sa.String(255), nullable=True),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False, server_default=sa.func.now()),
        sa.Column("updated_at", sa.DateTime(timezone=True), nullable=False, server_default=sa.func.now()),
        sa.CheckConstraint(
            "vendor IN ('mikrotik', 'origo', 'cudy', 'snmp', 'lldp', 'fdb', 'generic')",
            name="ck_integration_connection_vendor",
        ),
    )
    op.create_index("ix_integration_connections_vendor_enabled", "integration_connections", ["vendor", "enabled"])

    op.create_table(
        "integration_collection_runs",
        sa.Column("id", sa.Integer(), primary_key=True),
        sa.Column("connection_id", sa.Integer(), sa.ForeignKey("integration_connections.id", ondelete="CASCADE"), nullable=False),
        sa.Column("agent_id", sa.Integer(), sa.ForeignKey("network_agents.id", ondelete="SET NULL"), nullable=True),
        sa.Column("status", sa.String(24), nullable=False, server_default="completed"),
        sa.Column("observations_count", sa.Integer(), nullable=False, server_default="0"),
        sa.Column("observations_json", postgresql.JSONB(), nullable=True),
        sa.Column("structured_error", postgresql.JSONB(), nullable=True),
        sa.Column("started_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("completed_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False, server_default=sa.func.now()),
        sa.CheckConstraint("status IN ('queued', 'running', 'completed', 'failed')", name="ck_integration_collection_status"),
    )
    op.create_index("ix_integration_runs_conn_created", "integration_collection_runs", ["connection_id", "created_at"])


def downgrade():
    op.drop_index("ix_integration_runs_conn_created", table_name="integration_collection_runs")
    op.drop_table("integration_collection_runs")
    op.drop_index("ix_integration_connections_vendor_enabled", table_name="integration_connections")
    op.drop_table("integration_connections")
    op.drop_index("ix_monitoring_policies_enabled_next_run", table_name="monitoring_policies")
    op.drop_table("monitoring_policies")
    op.drop_index("ix_agent_jobs_agent_status_retry", table_name="agent_jobs")
    op.drop_index("ix_agent_jobs_status_lease_expires", table_name="agent_jobs")
    op.drop_constraint("ck_agent_job_timeout", "agent_jobs", type_="check")
    op.drop_constraint("ck_agent_job_max_attempts", "agent_jobs", type_="check")
    op.drop_column("agent_jobs", "policy_id")
    op.drop_column("agent_jobs", "failure_reason")
    op.drop_column("agent_jobs", "next_retry_at")
    op.drop_column("agent_jobs", "last_progress_at")
    op.drop_column("agent_jobs", "lease_expires_at")
    op.drop_column("agent_jobs", "execution_timeout")
    op.drop_column("agent_jobs", "max_attempts")
    op.drop_column("agent_jobs", "attempt_count")
