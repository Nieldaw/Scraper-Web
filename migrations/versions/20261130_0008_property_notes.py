"""Notes libres de l'utilisateur sur un bien (properties.notes).

Revision ID: 20261130_0008
Revises: 20261130_0007
Create Date: 2026-11-30
"""

import sqlalchemy as sa
from alembic import op

revision = "20261130_0008"
down_revision = "20261130_0007"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.add_column("properties", sa.Column("notes", sa.Text(), nullable=True))
    op.add_column(
        "properties", sa.Column("notes_updated_at", sa.DateTime(timezone=True), nullable=True)
    )


def downgrade() -> None:
    op.drop_column("properties", "notes_updated_at")
    op.drop_column("properties", "notes")
