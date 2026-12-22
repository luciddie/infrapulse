"""Add multi-site architecture: sites, user_site_scopes, site_id FKs, and site-scoped device IP uniqueness."""

from __future__ import annotations

import re
from uuid import uuid4

from alembic import op
import sqlalchemy as sa
from sqlalchemy.dialects import postgresql

revision = "o2d3e4f5a6b7"
down_revision = "n1c2d3e4f5a6"
branch_labels = None
depends_on = None

_SITE_FK_TABLES = (
    "devices",
    "network_agents",
    "scans",
    "monitoring_policies",
    "integration_connections",
    "incidents",
    "maintenance_windows",
    "report_schedules",
)


def _slugify(name: str, used: set[str]) -> str:
    base = re.sub(r"[^a-z0-9]+", "-", name.lower()).strip("-")[:48] or "site"
    candidate = base
    idx = 2
    while candidate in used:
        candidate = f"{base[:42]}-{idx}"
        idx += 1
    used.add(candidate)
    return candidate


def upgrade() -> None:
    op.create_table(
        "sites",
        sa.Column("id", sa.Integer(), autoincrement=True, nullable=False),
        sa.Column("site_uid", sa.Uuid(), nullable=False),
        sa.Column("code", sa.String(length=64), nullable=False),
        sa.Column("name", sa.String(length=120), nullable=False),
        sa.Column("timezone", sa.String(length=64), server_default="UTC", nullable=False),
        sa.Column("cidr_blocks", postgresql.JSONB(astext_type=sa.Text()), server_default="[]", nullable=False),
        sa.Column("sla_target_pct", sa.Float(), server_default="99.9", nullable=False),
        sa.Column("contact_info", sa.String(length=255), nullable=True),
        sa.Column("status", sa.String(length=24), server_default="active", nullable=False),
        sa.Column("notes", sa.Text(), nullable=True),
        sa.Column("created_at", sa.DateTime(timezone=True), server_default=sa.func.now(), nullable=False),
        sa.Column("updated_at", sa.DateTime(timezone=True), server_default=sa.func.now(), nullable=False),
        sa.CheckConstraint("status IN ('active', 'maintenance', 'archived')", name="ck_sites_status"),
        sa.CheckConstraint("sla_target_pct > 0 AND sla_target_pct <= 100", name="ck_sites_sla_target"),
        sa.PrimaryKeyConstraint("id"),
        sa.UniqueConstraint("site_uid"),
        sa.UniqueConstraint("code"),
        sa.UniqueConstraint("name"),
    )
    op.create_index("ix_sites_code", "sites", ["code"], unique=True)

    op.create_table(
        "user_site_scopes",
        sa.Column("id", sa.Integer(), autoincrement=True, nullable=False),
        sa.Column("user_id", sa.Integer(), nullable=False),
        sa.Column("site_id", sa.Integer(), nullable=False),
        sa.Column("created_at", sa.DateTime(timezone=True), server_default=sa.func.now(), nullable=False),
        sa.ForeignKeyConstraint(["site_id"], ["sites.id"], ondelete="CASCADE"),
        sa.ForeignKeyConstraint(["user_id"], ["users.id"], ondelete="CASCADE"),
        sa.PrimaryKeyConstraint("id"),
        sa.UniqueConstraint("user_id", "site_id", name="uq_user_site_scope"),
    )
    op.create_index("ix_user_site_scopes_user_id", "user_site_scopes", ["user_id"], unique=False)
    op.create_index("ix_user_site_scopes_site_id", "user_site_scopes", ["site_id"], unique=False)

    for tbl in _SITE_FK_TABLES:
        op.add_column(tbl, sa.Column("site_id", sa.Integer(), nullable=True))
        op.create_foreign_key(f"fk_{tbl}_site_id", tbl, "sites", ["site_id"], ["id"], ondelete="SET NULL")
        op.create_index(f"ix_{tbl}_site_id", tbl, ["site_id"], unique=False)

    # Backfill existing non-empty Device.site strings into normalized Site rows without data loss.
    conn = op.get_bind()
    existing_names = [
        row[0]
        for row in conn.execute(
            sa.text("SELECT DISTINCT btrim(site) FROM devices WHERE site IS NOT NULL AND btrim(site) <> '' ORDER BY 1")
        ).fetchall()
    ]
    used_codes: set[str] = set()
    for name in existing_names:
        code = _slugify(name, used_codes)
        site_id = conn.execute(
            sa.text(
                "INSERT INTO sites (site_uid, code, name, timezone, cidr_blocks, sla_target_pct, status) "
                "VALUES (:uid, :code, :name, 'UTC', '[]'::jsonb, 99.9, 'active') RETURNING id"
            ),
            {"uid": uuid4(), "code": code, "name": name},
        ).scalar_one()
        conn.execute(
            sa.text("UPDATE devices SET site_id = :sid WHERE btrim(site) = :name"),
            {"sid": site_id, "name": name},
        )

    conn.execute(
        sa.text(
            "UPDATE incidents i SET site_id = d.site_id "
            "FROM devices d WHERE i.device_id = d.id AND d.site_id IS NOT NULL"
        )
    )

    # Replace global unique ip_address index/constraint with site-scoped functional unique index.
    op.execute("ALTER TABLE devices DROP CONSTRAINT IF EXISTS devices_ip_address_key")
    op.execute("DROP INDEX IF EXISTS ix_devices_ip_address")
    op.create_index("ix_devices_ip_address", "devices", ["ip_address"], unique=False)
    op.execute("CREATE UNIQUE INDEX uq_devices_site_ip ON devices (COALESCE(site_id, 0), ip_address)")


def downgrade() -> None:
    conn = op.get_bind()
    dup = conn.execute(
        sa.text("SELECT ip_address FROM devices GROUP BY ip_address HAVING COUNT(*) > 1 LIMIT 1")
    ).first()
    if dup is not None:
        raise RuntimeError(f"Cannot downgrade multi-site IP index while duplicate IP exists across sites: {dup[0]}")

    op.execute("DROP INDEX IF EXISTS uq_devices_site_ip")
    op.execute("DROP INDEX IF EXISTS ix_devices_ip_address")
    op.create_index("ix_devices_ip_address", "devices", ["ip_address"], unique=True)

    for tbl in reversed(_SITE_FK_TABLES):
        op.drop_index(f"ix_{tbl}_site_id", table_name=tbl)
        op.drop_constraint(f"fk_{tbl}_site_id", tbl, type_="foreignkey")
        op.drop_column(tbl, "site_id")

    op.drop_index("ix_user_site_scopes_site_id", table_name="user_site_scopes")
    op.drop_index("ix_user_site_scopes_user_id", table_name="user_site_scopes")
    op.drop_table("user_site_scopes")
    op.drop_index("ix_sites_code", table_name="sites")
    op.drop_table("sites")
