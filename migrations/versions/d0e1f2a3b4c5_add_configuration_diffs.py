"""Add metadata-only configuration comparison history."""
from alembic import op
import sqlalchemy as sa

revision = "d0e1f2a3b4c5"
down_revision = "c9d0e1f2a3b4"
branch_labels = None
depends_on = None


def upgrade():
    op.create_unique_constraint("uq_archive_device_identity", "configuration_archives", ["archive_uid", "device_uid"])
    op.create_table(
        "configuration_diffs",
        sa.Column("current_archive_uid", sa.Uuid(as_uuid=True), primary_key=True),
        sa.Column("previous_archive_uid", sa.Uuid(as_uuid=True)),
        sa.Column("device_uid", sa.Uuid(as_uuid=True), nullable=False),
        sa.Column("evaluated_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("status", sa.String(16), nullable=False),
        sa.Column("error_code", sa.String(32)),
        sa.Column("config_interfaces_added", sa.Integer(), nullable=False, server_default="0"),
        sa.Column("config_interfaces_removed", sa.Integer(), nullable=False, server_default="0"),
        sa.Column("config_interfaces_modified", sa.Integer(), nullable=False, server_default="0"),
        sa.Column("config_bridges_added", sa.Integer(), nullable=False, server_default="0"),
        sa.Column("config_bridges_removed", sa.Integer(), nullable=False, server_default="0"),
        sa.Column("config_bridges_modified", sa.Integer(), nullable=False, server_default="0"),
        sa.Column("config_bridge_ports_added", sa.Integer(), nullable=False, server_default="0"),
        sa.Column("config_bridge_ports_removed", sa.Integer(), nullable=False, server_default="0"),
        sa.Column("config_bridge_ports_modified", sa.Integer(), nullable=False, server_default="0"),
        sa.Column("config_bridge_vlans_added", sa.Integer(), nullable=False, server_default="0"),
        sa.Column("config_bridge_vlans_removed", sa.Integer(), nullable=False, server_default="0"),
        sa.Column("config_bridge_vlans_modified", sa.Integer(), nullable=False, server_default="0"),
        sa.Column("config_vlans_added", sa.Integer(), nullable=False, server_default="0"),
        sa.Column("config_vlans_removed", sa.Integer(), nullable=False, server_default="0"),
        sa.Column("config_vlans_modified", sa.Integer(), nullable=False, server_default="0"),
        sa.Column("config_ipv4_added", sa.Integer(), nullable=False, server_default="0"),
        sa.Column("config_ipv4_removed", sa.Integer(), nullable=False, server_default="0"),
        sa.Column("config_ipv4_modified", sa.Integer(), nullable=False, server_default="0"),
        sa.ForeignKeyConstraint(["current_archive_uid", "device_uid"],
            ["configuration_archives.archive_uid", "configuration_archives.device_uid"],
            ondelete="RESTRICT", name="fk_diff_current_identity"),
        sa.ForeignKeyConstraint(["previous_archive_uid", "device_uid"],
            ["configuration_archives.archive_uid", "configuration_archives.device_uid"],
            ondelete="RESTRICT", name="fk_diff_previous_identity"),
        sa.CheckConstraint("status IN ('baseline', 'changed', 'unchanged', 'incompatible', 'error')", name="ck_diff_status"),
        sa.CheckConstraint("error_code IS NULL OR error_code IN ('incompatible_pair', 'key_unavailable', 'invalid_archive', 'invalid_snapshot')", name="ck_diff_error"),
        sa.CheckConstraint("(status = 'baseline' AND previous_archive_uid IS NULL) OR (status <> 'baseline' AND previous_archive_uid IS NOT NULL AND previous_archive_uid <> current_archive_uid) OR (status = 'error' AND previous_archive_uid IS NULL)", name="ck_diff_pair"),
        sa.CheckConstraint("(status IN ('baseline', 'changed', 'unchanged') AND error_code IS NULL) OR (status = 'incompatible' AND error_code IS NOT NULL AND error_code = 'incompatible_pair') OR (status = 'error' AND error_code IS NOT NULL AND error_code <> 'incompatible_pair')", name="ck_diff_lifecycle"),
        sa.CheckConstraint("config_interfaces_added BETWEEN 0 AND 4096 AND config_interfaces_removed BETWEEN 0 AND 4096 AND config_interfaces_modified BETWEEN 0 AND 4096 AND config_bridges_added BETWEEN 0 AND 4096 AND config_bridges_removed BETWEEN 0 AND 4096 AND config_bridges_modified BETWEEN 0 AND 4096 AND config_bridge_ports_added BETWEEN 0 AND 4096 AND config_bridge_ports_removed BETWEEN 0 AND 4096 AND config_bridge_ports_modified BETWEEN 0 AND 4096 AND config_bridge_vlans_added BETWEEN 0 AND 4096 AND config_bridge_vlans_removed BETWEEN 0 AND 4096 AND config_bridge_vlans_modified BETWEEN 0 AND 4096 AND config_vlans_added BETWEEN 0 AND 4096 AND config_vlans_removed BETWEEN 0 AND 4096 AND config_vlans_modified BETWEEN 0 AND 4096 AND config_ipv4_added BETWEEN 0 AND 4096 AND config_ipv4_removed BETWEEN 0 AND 4096 AND config_ipv4_modified BETWEEN 0 AND 4096", name="ck_diff_counts"),
        sa.CheckConstraint("(status = 'changed' AND (config_interfaces_added + config_bridges_added + config_bridge_ports_added + config_bridge_vlans_added + config_vlans_added + config_ipv4_added + config_interfaces_removed + config_bridges_removed + config_bridge_ports_removed + config_bridge_vlans_removed + config_vlans_removed + config_ipv4_removed + config_interfaces_modified + config_bridges_modified + config_bridge_ports_modified + config_bridge_vlans_modified + config_vlans_modified + config_ipv4_modified) > 0) OR (status <> 'changed' AND (config_interfaces_added + config_bridges_added + config_bridge_ports_added + config_bridge_vlans_added + config_vlans_added + config_ipv4_added + config_interfaces_removed + config_bridges_removed + config_bridge_ports_removed + config_bridge_vlans_removed + config_vlans_removed + config_ipv4_removed + config_interfaces_modified + config_bridges_modified + config_bridge_ports_modified + config_bridge_vlans_modified + config_vlans_modified + config_ipv4_modified) = 0)", name="ck_diff_totals"),
    )
    op.create_index("ix_diff_device_evaluated", "configuration_diffs", ["device_uid", "evaluated_at"])
    op.create_index("ix_diff_status_evaluated", "configuration_diffs", ["status", "evaluated_at"])
    op.create_index("ix_diff_previous_archive", "configuration_diffs", ["previous_archive_uid"])


def downgrade():
    op.drop_table("configuration_diffs")
    op.drop_constraint("uq_archive_device_identity", "configuration_archives", type_="unique")
