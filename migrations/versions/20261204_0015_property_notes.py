"""Notes par agent (property_notes) ; retrait de properties.user_id.

Préparation V4 : plusieurs agents peuvent annoter le même bien, d'où une table de notes plutôt
qu'un agent unique par bien. La colonne ``properties.user_id`` (migration 0014, jamais utilisée)
est supprimée. La note partagée historique ``properties.notes`` est inchangée.

Revision ID: 20261204_0015
Revises: 20261204_0014
Create Date: 2026-12-04
"""

import sqlalchemy as sa
from alembic import op
from sqlalchemy.dialects import postgresql

revision = "20261204_0015"
down_revision = "20261204_0014"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.drop_index("ix_properties_user_id", table_name="properties")
    op.drop_constraint("fk_properties_user_id", "properties", type_="foreignkey")
    op.drop_column("properties", "user_id")
    op.create_table(
        "property_notes",
        sa.Column("id", postgresql.UUID(as_uuid=True), primary_key=True),
        sa.Column(
            "property_id",
            postgresql.UUID(as_uuid=True),
            sa.ForeignKey("properties.id", ondelete="CASCADE"),
            nullable=False,
        ),
        sa.Column(
            "user_id",
            postgresql.UUID(as_uuid=True),
            sa.ForeignKey("users.id", ondelete="SET NULL"),
            nullable=True,
        ),
        sa.Column("note_text", sa.Text(), nullable=False),
        sa.Column(
            "created_at", sa.DateTime(timezone=True), nullable=False, server_default=sa.func.now()
        ),
        sa.Column(
            "updated_at", sa.DateTime(timezone=True), nullable=False, server_default=sa.func.now()
        ),
    )
    op.create_index("ix_property_notes_property_id", "property_notes", ["property_id"])
    op.create_index("ix_property_notes_user_id", "property_notes", ["user_id"])


def downgrade() -> None:
    op.drop_index("ix_property_notes_user_id", table_name="property_notes")
    op.drop_index("ix_property_notes_property_id", table_name="property_notes")
    op.drop_table("property_notes")
    op.add_column(
        "properties",
        sa.Column(
            "user_id",
            postgresql.UUID(as_uuid=True),
            sa.ForeignKey("users.id", ondelete="SET NULL", name="fk_properties_user_id"),
            nullable=True,
        ),
    )
    op.create_index("ix_properties_user_id", "properties", ["user_id"])
