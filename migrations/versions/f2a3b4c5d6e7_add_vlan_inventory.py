"""Add bounded latest VLAN inventory."""
from alembic import op
import sqlalchemy as sa
from sqlalchemy.dialects.postgresql import JSONB

revision = "f2a3b4c5d6e7"
down_revision = "e1f2a3b4c5d6"
branch_labels = None
depends_on = None


def upgrade():
    op.create_table(
        "vlan_inventory",
        sa.Column("device_uid", sa.Uuid(as_uuid=True), sa.ForeignKey("devices.device_uid", ondelete="CASCADE"), primary_key=True),
        sa.Column("attempt_uid", sa.Uuid(as_uuid=True), nullable=False),
        sa.Column("expected_ip", sa.String(15), nullable=False),
        sa.Column("attempt_started_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("attempt_finished_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("outcome", sa.String(16), nullable=False),
        sa.Column("error_code", sa.String(32), nullable=True),
        sa.Column("observation_ip", sa.String(15), nullable=True),
        sa.Column("observed_started_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("observed_finished_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("projection", JSONB(none_as_null=True), nullable=True),
        sa.CheckConstraint("outcome IN ('running', 'success', 'error')", name="ck_vlan_attempt_status"),
        sa.CheckConstraint("error_code IS NULL OR error_code IN ('timeout', 'authentication', 'transport', 'protocol', 'unsupported', 'limit', 'identity_changed', 'denied', 'interrupted', 'storage', 'tls_config')", name="ck_vlan_attempt_error"),
        sa.CheckConstraint("(outcome = 'running' AND attempt_finished_at IS NULL AND error_code IS NULL) OR (outcome = 'success' AND attempt_finished_at IS NOT NULL AND error_code IS NULL) OR (outcome = 'error' AND attempt_finished_at IS NOT NULL AND error_code IS NOT NULL)", name="ck_vlan_attempt_lifecycle"),
        sa.CheckConstraint("attempt_finished_at IS NULL OR attempt_finished_at >= attempt_started_at", name="ck_vlan_attempt_time"),
        sa.CheckConstraint("(observed_started_at IS NULL AND observed_finished_at IS NULL AND observation_ip IS NULL AND projection IS NULL) OR (observed_started_at IS NOT NULL AND observed_finished_at IS NOT NULL AND observation_ip IS NOT NULL AND projection IS NOT NULL AND observed_finished_at >= observed_started_at AND observed_finished_at <= COALESCE(attempt_finished_at, attempt_started_at))", name="ck_vlan_observation_lifecycle"),
        sa.CheckConstraint("outcome <> 'success' OR (projection IS NOT NULL AND observation_ip = expected_ip AND observed_started_at >= attempt_started_at AND observed_finished_at = attempt_finished_at)", name="ck_vlan_observation_success"),
        sa.CheckConstraint("projection IS NULL OR (jsonb_typeof(projection) = 'object' AND octet_length(projection::text) <= 8388608)", name="ck_vlan_projection_size"),
    )
    op.create_index("ix_vlan_inventory_outcome_started", "vlan_inventory", ["outcome", "attempt_started_at"])


def downgrade():
    op.drop_table("vlan_inventory")
