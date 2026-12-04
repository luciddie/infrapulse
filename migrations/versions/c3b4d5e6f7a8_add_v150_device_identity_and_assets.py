"""Add v1.5.0 device_uid, site, IP history, IP conflicts, and asset groups/tags.

Revision ID: c3b4d5e6f7a8
Revises: ab920bf341cd
Create Date: 2026-12-02 20:53:00.000000
"""
from typing import Sequence, Union
from uuid import uuid4

from alembic import op
import sqlalchemy as sa


revision: str = "c3b4d5e6f7a8"
down_revision: Union[str, Sequence[str], None] = "ab920bf341cd"
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
    op.add_column("devices", sa.Column("device_uid", sa.Uuid(), nullable=True))
    op.add_column("devices", sa.Column("site", sa.String(length=120), nullable=True))

    conn = op.get_bind()
    rows = conn.execute(
        sa.text("SELECT id, ip_address, mac_address, first_seen, last_seen FROM devices")
    ).fetchall()
    for row in rows:
        conn.execute(
            sa.text("UPDATE devices SET device_uid = :uid WHERE id = :id"),
            {"uid": uuid4(), "id": row.id},
        )

    op.alter_column("devices", "device_uid", nullable=False, server_default=sa.text("gen_random_uuid()"))
    op.create_index("ix_devices_device_uid", "devices", ["device_uid"], unique=True)

    op.create_table(
        "device_ip_history",
        sa.Column("id", sa.Integer(), autoincrement=True, nullable=False),
        sa.Column("device_id", sa.Integer(), nullable=False),
        sa.Column("ip_address", sa.String(length=45), nullable=False),
        sa.Column("mac_address", sa.String(length=17), nullable=True),
        sa.Column("is_current", sa.Boolean(), nullable=False, server_default=sa.text("true")),
        sa.Column("first_seen", sa.DateTime(timezone=True), server_default=sa.text("now()"), nullable=False),
        sa.Column("last_seen", sa.DateTime(timezone=True), server_default=sa.text("now()"), nullable=False),
        sa.ForeignKeyConstraint(["device_id"], ["devices.id"], ondelete="CASCADE"),
        sa.PrimaryKeyConstraint("id"),
    )
    op.create_index("ix_device_ip_history_device_id", "device_ip_history", ["device_id"])
    op.create_index("ix_device_ip_history_ip_address", "device_ip_history", ["ip_address"])
    op.create_index("ix_device_ip_history_is_current", "device_ip_history", ["is_current"])

    for row in rows:
        conn.execute(
            sa.text(
                "INSERT INTO device_ip_history (device_id, ip_address, mac_address, is_current, first_seen, last_seen) "
                "VALUES (:device_id, :ip_address, :mac_address, true, :first_seen, :last_seen)"
            ),
            {
                "device_id": row.id,
                "ip_address": row.ip_address,
                "mac_address": row.mac_address,
                "first_seen": row.first_seen,
                "last_seen": row.last_seen,
            },
        )

    op.create_table(
        "ip_conflicts",
        sa.Column("id", sa.Integer(), autoincrement=True, nullable=False),
        sa.Column("ip_address", sa.String(length=45), nullable=False),
        sa.Column("observed_macs", sa.JSON(), nullable=False),
        sa.Column("device_ids", sa.JSON(), nullable=False),
        sa.Column("status", sa.String(length=20), nullable=False, server_default="open"),
        sa.Column("detected_at", sa.DateTime(timezone=True), server_default=sa.text("now()"), nullable=False),
        sa.Column("last_seen_at", sa.DateTime(timezone=True), server_default=sa.text("now()"), nullable=False),
        sa.Column("resolved_at", sa.DateTime(timezone=True), nullable=True),
        sa.PrimaryKeyConstraint("id"),
    )
    op.create_index("ix_ip_conflicts_ip_address", "ip_conflicts", ["ip_address"])
    op.create_index("ix_ip_conflicts_status", "ip_conflicts", ["status"])

    op.create_table(
        "device_groups",
        sa.Column("id", sa.Integer(), autoincrement=True, nullable=False),
        sa.Column("name", sa.String(length=80), nullable=False),
        sa.Column("description", sa.Text(), nullable=True),
        sa.Column("created_at", sa.DateTime(timezone=True), server_default=sa.text("now()"), nullable=False),
        sa.PrimaryKeyConstraint("id"),
    )
    op.create_index("ix_device_groups_name", "device_groups", ["name"], unique=True)

    op.create_table(
        "device_group_members",
        sa.Column("id", sa.Integer(), autoincrement=True, nullable=False),
        sa.Column("group_id", sa.Integer(), nullable=False),
        sa.Column("device_id", sa.Integer(), nullable=False),
        sa.ForeignKeyConstraint(["device_id"], ["devices.id"], ondelete="CASCADE"),
        sa.ForeignKeyConstraint(["group_id"], ["device_groups.id"], ondelete="CASCADE"),
        sa.PrimaryKeyConstraint("id"),
        sa.UniqueConstraint("group_id", "device_id", name="uq_group_device"),
    )
    op.create_index("ix_device_group_members_group_id", "device_group_members", ["group_id"])
    op.create_index("ix_device_group_members_device_id", "device_group_members", ["device_id"])

    op.create_table(
        "device_tags",
        sa.Column("id", sa.Integer(), autoincrement=True, nullable=False),
        sa.Column("device_id", sa.Integer(), nullable=False),
        sa.Column("tag", sa.String(length=64), nullable=False),
        sa.ForeignKeyConstraint(["device_id"], ["devices.id"], ondelete="CASCADE"),
        sa.PrimaryKeyConstraint("id"),
        sa.UniqueConstraint("device_id", "tag", name="uq_device_tag"),
    )
    op.create_index("ix_device_tags_device_id", "device_tags", ["device_id"])
    op.create_index("ix_device_tags_tag", "device_tags", ["tag"])


def downgrade() -> None:
    op.drop_table("device_tags")
    op.drop_table("device_group_members")
    op.drop_table("device_groups")
    op.drop_table("ip_conflicts")
    op.drop_table("device_ip_history")
    op.drop_index("ix_devices_device_uid", table_name="devices")
    op.drop_column("devices", "site")
    op.drop_column("devices", "device_uid")
