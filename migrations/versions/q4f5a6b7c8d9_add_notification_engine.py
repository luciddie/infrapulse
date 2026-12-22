"""Add persistent notification engine tables: channels, rules, outbox, delivery_history."""

from __future__ import annotations

from alembic import op
import sqlalchemy as sa
from sqlalchemy.dialects import postgresql

revision = "q4f5a6b7c8d9"
down_revision = "p3e4f5a6b7c8"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.create_table(
        "notification_channels",
        sa.Column("id", sa.Integer(), autoincrement=True, nullable=False),
        sa.Column("site_id", sa.Integer(), nullable=True),
        sa.Column("name", sa.String(length=120), nullable=False),
        sa.Column("channel_type", sa.String(length=24), nullable=False),
        sa.Column("enabled", sa.Boolean(), nullable=False),
        sa.Column("config_json", postgresql.JSONB(astext_type=sa.Text()), nullable=False),
        sa.Column("secrets_encrypted", sa.Text(), nullable=True),
        sa.Column("last_tested_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("last_error", sa.String(length=500), nullable=True),
        sa.Column("created_at", sa.DateTime(timezone=True), server_default=sa.func.now(), nullable=False),
        sa.Column("updated_at", sa.DateTime(timezone=True), server_default=sa.func.now(), nullable=False),
        sa.CheckConstraint("channel_type IN ('telegram', 'email', 'webhook')", name="ck_notification_channel_type"),
        sa.ForeignKeyConstraint(["site_id"], ["sites.id"], ondelete="SET NULL"),
        sa.PrimaryKeyConstraint("id"),
        sa.UniqueConstraint("name"),
    )
    op.create_index("ix_notification_channels_site_id", "notification_channels", ["site_id"], unique=False)
    op.create_index("ix_notification_channels_channel_type", "notification_channels", ["channel_type"], unique=False)

    op.create_table(
        "notification_rules",
        sa.Column("id", sa.Integer(), autoincrement=True, nullable=False),
        sa.Column("site_id", sa.Integer(), nullable=True),
        sa.Column("name", sa.String(length=120), nullable=False),
        sa.Column("enabled", sa.Boolean(), nullable=False),
        sa.Column("device_id", sa.Integer(), nullable=True),
        sa.Column("device_group_id", sa.Integer(), nullable=True),
        sa.Column("event_types_json", postgresql.JSONB(astext_type=sa.Text()), nullable=False),
        sa.Column("min_severity", sa.String(length=16), server_default="warning", nullable=False),
        sa.Column("condition_json", postgresql.JSONB(astext_type=sa.Text()), nullable=False),
        sa.Column("cooldown_seconds", sa.Integer(), nullable=False),
        sa.Column("channel_ids_json", postgresql.JSONB(astext_type=sa.Text()), nullable=False),
        sa.Column("created_at", sa.DateTime(timezone=True), server_default=sa.func.now(), nullable=False),
        sa.Column("updated_at", sa.DateTime(timezone=True), server_default=sa.func.now(), nullable=False),
        sa.CheckConstraint("min_severity IN ('info', 'warning', 'critical')", name="ck_notification_rule_severity"),
        sa.CheckConstraint("cooldown_seconds >= 0 AND cooldown_seconds <= 86400", name="ck_notification_rule_cooldown"),
        sa.ForeignKeyConstraint(["device_group_id"], ["device_groups.id"], ondelete="SET NULL"),
        sa.ForeignKeyConstraint(["device_id"], ["devices.id"], ondelete="CASCADE"),
        sa.ForeignKeyConstraint(["site_id"], ["sites.id"], ondelete="SET NULL"),
        sa.PrimaryKeyConstraint("id"),
        sa.UniqueConstraint("name"),
    )
    op.create_index("ix_notification_rules_site_id", "notification_rules", ["site_id"], unique=False)
    op.create_index("ix_notification_rules_device_id", "notification_rules", ["device_id"], unique=False)
    op.create_index("ix_notification_rules_device_group_id", "notification_rules", ["device_group_id"], unique=False)

    op.create_table(
        "notification_outbox",
        sa.Column("id", sa.Integer(), autoincrement=True, nullable=False),
        sa.Column("outbox_uid", sa.Uuid(), nullable=False),
        sa.Column("site_id", sa.Integer(), nullable=True),
        sa.Column("rule_id", sa.Integer(), nullable=True),
        sa.Column("channel_id", sa.Integer(), nullable=False),
        sa.Column("device_id", sa.Integer(), nullable=True),
        sa.Column("event_type", sa.String(length=64), nullable=False),
        sa.Column("severity", sa.String(length=16), nullable=False),
        sa.Column("dedup_key", sa.String(length=255), nullable=False),
        sa.Column("title", sa.String(length=200), nullable=False),
        sa.Column("message", sa.Text(), nullable=False),
        sa.Column("payload_json", postgresql.JSONB(astext_type=sa.Text()), nullable=False),
        sa.Column("status", sa.String(length=24), server_default="pending", nullable=False),
        sa.Column("attempt_count", sa.Integer(), nullable=False),
        sa.Column("max_attempts", sa.Integer(), nullable=False),
        sa.Column("next_attempt_at", sa.DateTime(timezone=True), server_default=sa.func.now(), nullable=False),
        sa.Column("locked_by", sa.String(length=64), nullable=True),
        sa.Column("locked_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("last_error", sa.String(length=500), nullable=True),
        sa.Column("sent_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("created_at", sa.DateTime(timezone=True), server_default=sa.func.now(), nullable=False),
        sa.CheckConstraint("status IN ('pending', 'processing', 'sent', 'failed', 'suppressed')", name="ck_notification_outbox_status"),
        sa.ForeignKeyConstraint(["channel_id"], ["notification_channels.id"], ondelete="CASCADE"),
        sa.ForeignKeyConstraint(["device_id"], ["devices.id"], ondelete="SET NULL"),
        sa.ForeignKeyConstraint(["rule_id"], ["notification_rules.id"], ondelete="SET NULL"),
        sa.ForeignKeyConstraint(["site_id"], ["sites.id"], ondelete="SET NULL"),
        sa.PrimaryKeyConstraint("id"),
        sa.UniqueConstraint("outbox_uid"),
    )
    op.create_index("ix_notification_outbox_site_id", "notification_outbox", ["site_id"], unique=False)
    op.create_index("ix_notification_outbox_rule_id", "notification_outbox", ["rule_id"], unique=False)
    op.create_index("ix_notification_outbox_channel_id", "notification_outbox", ["channel_id"], unique=False)
    op.create_index("ix_notification_outbox_device_id", "notification_outbox", ["device_id"], unique=False)
    op.create_index("ix_notification_outbox_dedup_key", "notification_outbox", ["dedup_key"], unique=False)
    op.create_index("ix_notif_outbox_status_next", "notification_outbox", ["status", "next_attempt_at"], unique=False)
    op.create_index("ix_notif_outbox_dedup_created", "notification_outbox", ["dedup_key", "created_at"], unique=False)

    op.create_table(
        "notification_delivery_history",
        sa.Column("id", sa.Integer(), autoincrement=True, nullable=False),
        sa.Column("outbox_id", sa.Integer(), nullable=False),
        sa.Column("site_id", sa.Integer(), nullable=True),
        sa.Column("channel_id", sa.Integer(), nullable=False),
        sa.Column("attempt_number", sa.Integer(), nullable=False),
        sa.Column("status", sa.String(length=24), nullable=False),
        sa.Column("response_code", sa.Integer(), nullable=True),
        sa.Column("error_message", sa.String(length=500), nullable=True),
        sa.Column("latency_ms", sa.Integer(), nullable=True),
        sa.Column("attempted_at", sa.DateTime(timezone=True), server_default=sa.func.now(), nullable=False),
        sa.CheckConstraint("status IN ('sent', 'failed', 'suppressed', 'rate_limited')", name="ck_notification_delivery_status"),
        sa.ForeignKeyConstraint(["channel_id"], ["notification_channels.id"], ondelete="CASCADE"),
        sa.ForeignKeyConstraint(["outbox_id"], ["notification_outbox.id"], ondelete="CASCADE"),
        sa.ForeignKeyConstraint(["site_id"], ["sites.id"], ondelete="SET NULL"),
        sa.PrimaryKeyConstraint("id"),
    )
    op.create_index("ix_notification_delivery_history_outbox_id", "notification_delivery_history", ["outbox_id"], unique=False)
    op.create_index("ix_notification_delivery_history_site_id", "notification_delivery_history", ["site_id"], unique=False)
    op.create_index("ix_notification_delivery_history_channel_id", "notification_delivery_history", ["channel_id"], unique=False)
    op.create_index("ix_notification_delivery_history_attempted_at", "notification_delivery_history", ["attempted_at"], unique=False)


def downgrade() -> None:
    op.drop_index("ix_notification_delivery_history_attempted_at", table_name="notification_delivery_history")
    op.drop_index("ix_notification_delivery_history_channel_id", table_name="notification_delivery_history")
    op.drop_index("ix_notification_delivery_history_site_id", table_name="notification_delivery_history")
    op.drop_index("ix_notification_delivery_history_outbox_id", table_name="notification_delivery_history")
    op.drop_table("notification_delivery_history")

    op.drop_index("ix_notif_outbox_dedup_created", table_name="notification_outbox")
    op.drop_index("ix_notif_outbox_status_next", table_name="notification_outbox")
    op.drop_index("ix_notification_outbox_dedup_key", table_name="notification_outbox")
    op.drop_index("ix_notification_outbox_device_id", table_name="notification_outbox")
    op.drop_index("ix_notification_outbox_channel_id", table_name="notification_outbox")
    op.drop_index("ix_notification_outbox_rule_id", table_name="notification_outbox")
    op.drop_index("ix_notification_outbox_site_id", table_name="notification_outbox")
    op.drop_table("notification_outbox")

    op.drop_index("ix_notification_rules_device_group_id", table_name="notification_rules")
    op.drop_index("ix_notification_rules_device_id", table_name="notification_rules")
    op.drop_index("ix_notification_rules_site_id", table_name="notification_rules")
    op.drop_table("notification_rules")

    op.drop_index("ix_notification_channels_channel_type", table_name="notification_channels")
    op.drop_index("ix_notification_channels_site_id", table_name="notification_channels")
    op.drop_table("notification_channels")
