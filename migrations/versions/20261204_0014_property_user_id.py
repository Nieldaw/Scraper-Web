"""Agent responsable d'un bien (properties.user_id).

Préparation V4 (authentification, multi-utilisateurs). Colonne facultative : les biens
existants restent sans agent (NULL) et l'application fonctionne comme avant. Supprimer un
compte remet ses biens à NULL (ON DELETE SET NULL), sans supprimer de bien.

Revision ID: 20261204_0014
Revises: 20261204_0013
Create Date: 2026-12-04
"""

import sqlalchemy as sa
from alembic import op
from sqlalchemy.dialects import postgresql

revision = "20261204_0014"
down_revision = "20261204_0013"
branch_labels = None
depends_on = None


def upgrade() -> None:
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


def downgrade() -> None:
    op.drop_index("ix_properties_user_id", table_name="properties")
    op.drop_constraint("fk_properties_user_id", "properties", type_="foreignkey")
    op.drop_column("properties", "user_id")
