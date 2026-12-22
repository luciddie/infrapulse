"""Drop hardcoded vendor check constraint so Integration SDK v2 connectors can register dynamically."""

from __future__ import annotations

from alembic import op

revision = "r5a6b7c8d9e0"
down_revision = "q4f5a6b7c8d9"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.execute("ALTER TABLE integration_connections DROP CONSTRAINT IF EXISTS ck_integration_connection_vendor")


def downgrade() -> None:
    op.create_check_constraint(
        "ck_integration_connection_vendor",
        "integration_connections",
        "vendor IN ('mikrotik', 'origo', 'cudy', 'snmp', 'lldp', 'fdb', 'generic')",
    )
