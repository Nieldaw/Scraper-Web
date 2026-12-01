"""Paires de doublons ignorées (ignored_duplicates).

Revision ID: 20261201_0010
Revises: 20261201_0009
Create Date: 2026-12-01
"""

import sqlalchemy as sa
from alembic import op
from sqlalchemy.dialects import postgresql

revision = "20261201_0010"
down_revision = "20261201_0009"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.create_table(
        "ignored_duplicates",
        sa.Column("id", postgresql.UUID(as_uuid=True), primary_key=True),
        sa.Column(
            "property_a_id",
            postgresql.UUID(as_uuid=True),
            sa.ForeignKey("properties.id", ondelete="CASCADE"),
            nullable=False,
        ),
        sa.Column(
            "property_b_id",
            postgresql.UUID(as_uuid=True),
            sa.ForeignKey("properties.id", ondelete="CASCADE"),
            nullable=False,
        ),
        sa.Column("score", sa.Integer(), nullable=True),
        sa.Column("ignored_at", sa.DateTime(timezone=True), nullable=False),
        sa.UniqueConstraint("property_a_id", "property_b_id", name="uq_ignored_duplicate_pair"),
    )
    op.create_index("ix_ignored_duplicates_property_a_id", "ignored_duplicates", ["property_a_id"])
    op.create_index("ix_ignored_duplicates_property_b_id", "ignored_duplicates", ["property_b_id"])


def downgrade() -> None:
    op.drop_index("ix_ignored_duplicates_property_b_id", table_name="ignored_duplicates")
    op.drop_index("ix_ignored_duplicates_property_a_id", table_name="ignored_duplicates")
    op.drop_table("ignored_duplicates")
