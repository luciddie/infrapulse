"""Add device intelligence columns and hotel room mapping tables."""
from alembic import op
import sqlalchemy as sa

revision = "b2c3d4e5f6a7"
down_revision = "a1b2c3d4e5f6"
branch_labels = None
depends_on = None


def upgrade():
    op.add_column("devices", sa.Column("device_model", sa.String(120), nullable=True))
    op.add_column("devices", sa.Column("classification_confidence", sa.Float(), nullable=True))
    op.add_column("devices", sa.Column("classification_source", sa.String(40), nullable=True))
    op.add_column(
        "devices",
        sa.Column(
            "classification_manual",
            sa.Boolean(),
            nullable=False,
            server_default=sa.false(),
        ),
    )

    op.create_table(
        "hotel_rooms",
        sa.Column("id", sa.Integer(), primary_key=True),
        sa.Column("hotel_name", sa.String(120), nullable=False, server_default="Cosmos Stay"),
        sa.Column("building", sa.String(80), nullable=False, server_default="Main"),
        sa.Column("section", sa.String(80), nullable=True),
        sa.Column("floor", sa.String(40), nullable=False, server_default="1"),
        sa.Column("room_number", sa.String(40), nullable=False),
        sa.Column("zone", sa.String(120), nullable=True),
        sa.Column("notes", sa.Text(), nullable=True),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False, server_default=sa.func.now()),
        sa.Column("updated_at", sa.DateTime(timezone=True), nullable=False, server_default=sa.func.now()),
        sa.UniqueConstraint("building", "room_number", name="uq_hotel_room_building_number"),
    )
    op.create_index("ix_hotel_rooms_room_number", "hotel_rooms", ["room_number"])

    op.create_table(
        "hotel_room_assignments",
        sa.Column("id", sa.Integer(), primary_key=True),
        sa.Column(
            "room_id",
            sa.Integer(),
            sa.ForeignKey("hotel_rooms.id", ondelete="CASCADE"),
            nullable=False,
        ),
        sa.Column(
            "device_id",
            sa.Integer(),
            sa.ForeignKey("devices.id", ondelete="SET NULL"),
            nullable=True,
        ),
        sa.Column("mac_address", sa.String(17), nullable=True),
        sa.Column("role", sa.String(32), nullable=False, server_default="other"),
        sa.Column("switch_ip", sa.String(45), nullable=True),
        sa.Column("switch_port", sa.String(64), nullable=True),
        sa.Column("source", sa.String(32), nullable=False, server_default="manual"),
        sa.Column("notes", sa.Text(), nullable=True),
        sa.Column("verified_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False, server_default=sa.func.now()),
        sa.Column("updated_at", sa.DateTime(timezone=True), nullable=False, server_default=sa.func.now()),
        sa.CheckConstraint(
            "role IN ('tv', 'ip_phone', 'access_point', 'iot', 'switch', 'other')",
            name="ck_hotel_assignment_role",
        ),
    )
    op.create_index("ix_hotel_assignments_mac", "hotel_room_assignments", ["mac_address"])
    op.create_index("ix_hotel_assignments_room", "hotel_room_assignments", ["room_id"])


def downgrade():
    op.drop_index("ix_hotel_assignments_room", table_name="hotel_room_assignments")
    op.drop_index("ix_hotel_assignments_mac", table_name="hotel_room_assignments")
    op.drop_table("hotel_room_assignments")
    op.drop_index("ix_hotel_rooms_room_number", table_name="hotel_rooms")
    op.drop_table("hotel_rooms")
    op.drop_column("devices", "classification_manual")
    op.drop_column("devices", "classification_source")
    op.drop_column("devices", "classification_confidence")
    op.drop_column("devices", "device_model")
