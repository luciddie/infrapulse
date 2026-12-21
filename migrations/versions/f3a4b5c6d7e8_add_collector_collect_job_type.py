"""Add collector_collect job type and agent_jobs.connection_id.

Revision ID: f3a4b5c6d7e8
Revises: e2f3a4b5c6d7
Create Date: 2026-12-09
"""

from alembic import op
import sqlalchemy as sa


revision = "f3a4b5c6d7e8"
down_revision = "e2f3a4b5c6d7"
branch_labels = None
depends_on = None


def upgrade():
    op.add_column("agent_jobs", sa.Column("connection_id", sa.Integer(), nullable=True))
    op.drop_constraint("ck_agent_job_type", "agent_jobs", type_="check")
    op.create_check_constraint(
        "ck_agent_job_type",
        "agent_jobs",
        "job_type IN ('scan_cidr', 'scan_segmented', 'arp_refresh', 'ping_batch', 'collector_collect')",
    )


def downgrade():
    op.drop_constraint("ck_agent_job_type", "agent_jobs", type_="check")
    op.create_check_constraint(
        "ck_agent_job_type",
        "agent_jobs",
        "job_type IN ('scan_cidr', 'scan_segmented', 'arp_refresh', 'ping_batch')",
    )
    op.drop_column("agent_jobs", "connection_id")
