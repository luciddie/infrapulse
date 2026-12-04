"""Add encrypted configuration backup history."""
from alembic import op
import sqlalchemy as sa

revision = "c9d0e1f2a3b4"
down_revision = "b8c9d0e1f2a3"
branch_labels = None
depends_on = None


def upgrade():
    op.create_table(
        "configuration_backup_attempts",
        sa.Column("id", sa.Uuid(as_uuid=True), primary_key=True),
        sa.Column("device_uid", sa.Uuid(as_uuid=True), nullable=False),
        sa.Column("expected_ip", sa.String(15), nullable=False),
        sa.Column("started_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("finished_at", sa.DateTime(timezone=True)),
        sa.Column("outcome", sa.String(16), nullable=False),
        sa.Column("error_code", sa.String(32)),
        sa.UniqueConstraint("id", "device_uid", "expected_ip", name="uq_backup_attempt_identity"),
        sa.CheckConstraint("outcome IN ('running', 'success', 'error')", name="ck_backup_attempt_outcome"),
        sa.CheckConstraint("error_code IS NULL OR error_code IN ('timeout', 'authentication', 'transport', 'protocol', 'unsupported', 'limit', 'identity_changed', 'denied', 'crypto', 'interrupted', 'storage')", name="ck_backup_attempt_error"),
        sa.CheckConstraint("(outcome = 'running' AND finished_at IS NULL AND error_code IS NULL) OR (outcome = 'success' AND finished_at IS NOT NULL AND error_code IS NULL) OR (outcome = 'error' AND finished_at IS NOT NULL AND error_code IS NOT NULL)", name="ck_backup_attempt_lifecycle"),
        sa.CheckConstraint("finished_at IS NULL OR finished_at >= started_at", name="ck_backup_attempt_time"),
    )
    op.create_index("ix_backup_attempt_device_started", "configuration_backup_attempts", ["device_uid", "started_at"])
    op.create_index("uq_backup_running_device", "configuration_backup_attempts", ["device_uid"], unique=True, postgresql_where=sa.text("outcome = 'running'"))
    op.create_table(
        "configuration_archives",
        sa.Column("archive_uid", sa.Uuid(as_uuid=True), primary_key=True),
        sa.Column("attempt_id", sa.Uuid(as_uuid=True), nullable=False),
        sa.Column("device_uid", sa.Uuid(as_uuid=True), nullable=False),
        sa.Column("expected_ip", sa.String(15), nullable=False),
        sa.Column("schema_version", sa.Integer(), nullable=False),
        sa.Column("started_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("finished_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("key_id", sa.String(64), nullable=False),
        sa.Column("payload_size", sa.Integer(), nullable=False),
        sa.Column("nonce", sa.LargeBinary(), nullable=False),
        sa.Column("ciphertext", sa.LargeBinary(), nullable=False),
        sa.ForeignKeyConstraint(["attempt_id", "device_uid", "expected_ip"],
            ["configuration_backup_attempts.id", "configuration_backup_attempts.device_uid",
             "configuration_backup_attempts.expected_ip"], ondelete="RESTRICT",
            name="fk_archive_attempt_identity"),
        sa.UniqueConstraint("attempt_id", name="uq_archive_attempt"),
        sa.UniqueConstraint("key_id", "nonce", name="uq_archive_key_nonce"),
        sa.CheckConstraint("schema_version BETWEEN 1 AND 65535", name="ck_archive_schema"),
        sa.CheckConstraint("finished_at >= started_at", name="ck_archive_time"),
        sa.CheckConstraint("octet_length(nonce) = 12", name="ck_archive_nonce"),
        sa.CheckConstraint("payload_size BETWEEN 1 AND 2097152 AND octet_length(ciphertext) = payload_size + 48", name="ck_archive_size"),
    )
    op.create_index("ix_archive_device_started", "configuration_archives", ["device_uid", "started_at"])


def downgrade():
    op.drop_table("configuration_archives")
    op.drop_table("configuration_backup_attempts")
