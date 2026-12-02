"""Add operator-managed device inventory fields."""

from alembic import op
import sqlalchemy as sa

revision = "9bfce20ab713"
down_revision = "e47d2457841d"
branch_labels = None
depends_on = None

FIELDS = (
    ("display_name", sa.String(255)),
    ("category", sa.String(80)),
    ("location", sa.String(255)),
    ("floor", sa.String(40)),
    ("zone", sa.String(120)),
    ("asset_tag", sa.String(120)),
    ("notes", sa.Text()),
)


def upgrade():
    for name, kind in FIELDS:
        op.add_column("devices", sa.Column(name, kind, nullable=True))


def downgrade():
    for name, _ in reversed(FIELDS):
        op.drop_column("devices", name)
