"""Add unified infrastructure_changes table and backfill existing events."""

from __future__ import annotations

from alembic import op
import sqlalchemy as sa
from sqlalchemy.dialects import postgresql

revision = "p3e4f5a6b7c8"
down_revision = "o2d3e4f5a6b7"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.create_table(
        "infrastructure_changes",
        sa.Column("id", sa.Integer(), autoincrement=True, nullable=False),
        sa.Column("change_uid", sa.Uuid(), nullable=False),
        sa.Column("site_id", sa.Integer(), nullable=True),
        sa.Column("device_id", sa.Integer(), nullable=True),
        sa.Column("category", sa.String(length=32), nullable=False),
        sa.Column("event_type", sa.String(length=64), nullable=False),
        sa.Column("severity", sa.String(length=16), server_default="info", nullable=False),
        sa.Column("source", sa.String(length=64), nullable=False),
        sa.Column("summary", sa.String(length=255), nullable=False),
        sa.Column("details", postgresql.JSONB(astext_type=sa.Text()), nullable=False),
        sa.Column("created_at", sa.DateTime(timezone=True), server_default=sa.func.now(), nullable=False),
        sa.CheckConstraint(
            "category IN ('device_lifecycle', 'ip_mac_change', 'topology_link', 'config_change', 'flapping', 'incident')",
            name="ck_infra_changes_category",
        ),
        sa.CheckConstraint("severity IN ('info', 'warning', 'critical')", name="ck_infra_changes_severity"),
        sa.ForeignKeyConstraint(["device_id"], ["devices.id"], ondelete="CASCADE"),
        sa.ForeignKeyConstraint(["site_id"], ["sites.id"], ondelete="SET NULL"),
        sa.PrimaryKeyConstraint("id"),
        sa.UniqueConstraint("change_uid"),
    )
    op.create_index("ix_infrastructure_changes_site_id", "infrastructure_changes", ["site_id"], unique=False)
    op.create_index("ix_infrastructure_changes_device_id", "infrastructure_changes", ["device_id"], unique=False)
    op.create_index("ix_infrastructure_changes_category", "infrastructure_changes", ["category"], unique=False)
    op.create_index("ix_infrastructure_changes_event_type", "infrastructure_changes", ["event_type"], unique=False)
    op.create_index("ix_infrastructure_changes_severity", "infrastructure_changes", ["severity"], unique=False)
    op.create_index("ix_infrastructure_changes_created_at", "infrastructure_changes", ["created_at"], unique=False)
    op.create_index("ix_infra_changes_site_created", "infrastructure_changes", ["site_id", "created_at"], unique=False)
    op.create_index("ix_infra_changes_device_created", "infrastructure_changes", ["device_id", "created_at"], unique=False)
    op.create_index("ix_infra_changes_category_severity", "infrastructure_changes", ["category", "severity"], unique=False)

    # Backfill existing DeviceEvent records without data loss.
    op.execute(
        """
        INSERT INTO infrastructure_changes (change_uid, site_id, device_id, category, event_type, severity, source, summary, details, created_at)
        SELECT
            gen_random_uuid(),
            d.site_id,
            de.device_id,
            CASE
                WHEN de.event_type IN ('IP_CHANGED', 'MAC_DISCOVERED', 'IP_CONFLICT') THEN 'ip_mac_change'
                ELSE 'device_lifecycle'
            END,
            de.event_type,
            CASE
                WHEN de.event_type IN ('DEVICE_OFFLINE', 'IP_CONFLICT') THEN 'warning'
                ELSE 'info'
            END,
            de.source,
            de.event_type || ' on ' || d.ip_address,
            de.details::jsonb,
            de.created_at
        FROM device_events de
        JOIN devices d ON d.id = de.device_id
        """
    )


def downgrade() -> None:
    op.drop_index("ix_infra_changes_category_severity", table_name="infrastructure_changes")
    op.drop_index("ix_infra_changes_device_created", table_name="infrastructure_changes")
    op.drop_index("ix_infra_changes_site_created", table_name="infrastructure_changes")
    op.drop_index("ix_infrastructure_changes_created_at", table_name="infrastructure_changes")
    op.drop_index("ix_infrastructure_changes_severity", table_name="infrastructure_changes")
    op.drop_index("ix_infrastructure_changes_event_type", table_name="infrastructure_changes")
    op.drop_index("ix_infrastructure_changes_category", table_name="infrastructure_changes")
    op.drop_index("ix_infrastructure_changes_device_id", table_name="infrastructure_changes")
    op.drop_index("ix_infrastructure_changes_site_id", table_name="infrastructure_changes")
    op.drop_table("infrastructure_changes")
