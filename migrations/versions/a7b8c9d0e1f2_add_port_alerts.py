"""Add persistent port alert rules and incident history.

Revision ID: a7b8c9d0e1f2
Revises: f6a7b8c9d0e1
"""
from alembic import op
import sqlalchemy as sa

revision = "a7b8c9d0e1f2"
down_revision = "f6a7b8c9d0e1"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.create_table(
        "port_alert_rules",
        sa.Column("id", sa.BigInteger(), primary_key=True),
        sa.Column("device_uid", sa.Uuid(as_uuid=True), nullable=False),
        sa.Column("collector", sa.String(32), nullable=False),
        sa.Column("interface_key", sa.String(128), nullable=False),
        sa.Column("expected_name", sa.String(255), nullable=False),
        sa.Column("expected_mac", sa.String(17)),
        sa.Column("kind", sa.String(32), nullable=False),
        sa.Column("enabled", sa.Boolean(), nullable=False, server_default=sa.text("false")),
        sa.Column("max_gap_seconds", sa.Integer(), nullable=False),
        sa.Column("consecutive", sa.Integer()),
        sa.Column("flap_window_seconds", sa.Integer(), nullable=False),
        sa.Column("flap_threshold", sa.Integer(), nullable=False),
        sa.Column("open_threshold", sa.Float()),
        sa.Column("recovery_threshold", sa.Float()),
        sa.Column("allow_estimated", sa.Boolean(), nullable=False, server_default=sa.text("false")),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False, server_default=sa.func.now()),
        sa.Column("evaluate_after", sa.DateTime(timezone=True), nullable=False, server_default=sa.func.now()),
        sa.Column("cursor_at", sa.DateTime(timezone=True)),
        sa.Column("last_outcome", sa.String(64)),
        sa.UniqueConstraint("device_uid", "collector", "interface_key", "kind", name="uq_port_alert_rule_identity"),
        sa.CheckConstraint("collector IN ('snmp', 'routeros')", name="ck_port_alert_collector"),
        sa.CheckConstraint("kind IN ('link_down', 'flapping', 'utilization', 'errors', 'discards')", name="ck_port_alert_kind"),
        sa.CheckConstraint("max_gap_seconds BETWEEN 1 AND 3600", name="ck_port_alert_gap"),
        sa.CheckConstraint("consecutive BETWEEN 2 AND 20", name="ck_port_alert_streak"),
        sa.CheckConstraint("flap_window_seconds BETWEEN 60 AND 3600 AND flap_threshold BETWEEN 2 AND 100", name="ck_port_alert_flap"),
        sa.CheckConstraint("""(
            kind IN ('link_down', 'flapping') AND open_threshold IS NULL AND recovery_threshold IS NULL
        ) OR (
            kind IN ('utilization', 'errors', 'discards')
            AND open_threshold IS NOT NULL AND recovery_threshold IS NOT NULL
            AND open_threshold > recovery_threshold AND recovery_threshold >= 0
            AND open_threshold < 'Infinity'::double precision
            AND (kind <> 'utilization' OR open_threshold <= 100)
        )""", name="ck_port_alert_thresholds"),
    )
    op.create_table(
        "port_incidents",
        sa.Column("id", sa.BigInteger(), primary_key=True),
        sa.Column("rule_id", sa.BigInteger(), sa.ForeignKey("port_alert_rules.id", ondelete="RESTRICT"), nullable=False),
        sa.Column("status", sa.String(16), nullable=False),
        sa.Column("reason", sa.String(64), nullable=False),
        sa.Column("started_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("opened_value", sa.Float()),
        sa.Column("resolved_at", sa.DateTime(timezone=True)),
        sa.Column("recovery_reason", sa.String(64)),
        sa.Column("resolved_value", sa.Float()),
        sa.CheckConstraint("status IN ('open', 'resolved')", name="ck_port_incident_status"),
        sa.CheckConstraint("(status = 'open' AND resolved_at IS NULL AND recovery_reason IS NULL) OR (status = 'resolved' AND resolved_at IS NOT NULL AND resolved_at >= started_at AND recovery_reason IS NOT NULL)", name="ck_port_incident_lifecycle"),
    )
    op.create_index("uq_port_incident_open_rule", "port_incidents", ["rule_id"], unique=True,
                    postgresql_where=sa.text("status = 'open'"))
    op.create_index("ix_port_incident_rule_started", "port_incidents", ["rule_id", "started_at"])


def downgrade() -> None:
    op.drop_table("port_incidents")
    op.drop_table("port_alert_rules")
