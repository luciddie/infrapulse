"""Add retention run audit and history selection indexes."""
from alembic import op
import sqlalchemy as sa

revision = "e7f8a9b0c1d2"
down_revision = "d6e7f8a9b0c1"
branch_labels = None
depends_on = None


def upgrade():
    op.create_table(
        "retention_runs",
        sa.Column("run_uid", sa.Uuid(as_uuid=True), primary_key=True),
        sa.Column("dataset", sa.String(32), nullable=False),
        sa.Column("cutoff_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("started_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("finished_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("batch_size", sa.Integer(), nullable=False),
        sa.Column("deleted_count", sa.Integer(), nullable=False),
        sa.Column("outcome", sa.String(16), nullable=False),
        sa.Column("error_code", sa.String(32), nullable=True),
        sa.CheckConstraint("dataset IN ('health_checks', 'service_checks', 'interface_samples', 'collection_runs', 'device_incidents', 'service_incidents', 'port_incidents', 'configuration_archives', 'backup_attempts', 'maintenance_history')", name="ck_retention_run_dataset"),
        sa.CheckConstraint("finished_at >= started_at AND cutoff_at <= started_at", name="ck_retention_run_time"),
        sa.CheckConstraint("batch_size BETWEEN 1 AND 500 AND deleted_count BETWEEN 0 AND batch_size", name="ck_retention_run_counts"),
        sa.CheckConstraint("(outcome = 'success' AND error_code IS NULL) OR (outcome = 'error' AND deleted_count = 0 AND error_code IS NOT NULL AND error_code IN ('storage', 'timeout', 'lock_conflict', 'capacity', 'unsupported', 'interrupted'))", name="ck_retention_run_outcome"),
    )
    op.create_index("ix_retention_runs_finished", "retention_runs", ["finished_at", "run_uid"])
    op.create_index("ix_retention_runs_dataset_finished", "retention_runs", ["dataset", "finished_at", "run_uid"])
    op.create_index("ix_health_checks_retention_subject", "health_checks", ["device_id","checked_at","id"])
    op.create_index("ix_health_checks_retention_age", "health_checks", ["checked_at","id"])
    op.create_index("ix_service_checks_retention_subject", "service_checks", ["service_id","checked_at","id"])
    op.create_index("ix_service_checks_retention_age", "service_checks", ["checked_at","id"])
    op.create_index("ix_interface_samples_retention_age", "interface_samples", ["collected_at","id"])
    op.create_index("ix_collection_runs_retention_subject", "collection_runs", ["device_id","finished_at","id"])
    op.create_index("ix_collection_runs_retention_age", "collection_runs", ["finished_at","id"])


def downgrade():
    op.drop_index("ix_collection_runs_retention_age", table_name="collection_runs")
    op.drop_index("ix_collection_runs_retention_subject", table_name="collection_runs")
    op.drop_index("ix_interface_samples_retention_age", table_name="interface_samples")
    op.drop_index("ix_service_checks_retention_age", table_name="service_checks")
    op.drop_index("ix_service_checks_retention_subject", table_name="service_checks")
    op.drop_index("ix_health_checks_retention_age", table_name="health_checks")
    op.drop_index("ix_health_checks_retention_subject", table_name="health_checks")
    op.drop_table("retention_runs")
