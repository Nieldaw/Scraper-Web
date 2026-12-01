"""Alertes de mandats déjà envoyées (mandate_alerts).

Revision ID: 20261201_0011
Revises: 20261201_0010
Create Date: 2026-12-01
"""

import sqlalchemy as sa
from alembic import op
from sqlalchemy.dialects import postgresql

revision = "20261201_0011"
down_revision = "20261201_0010"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.create_table(
        "mandate_alerts",
        sa.Column("id", postgresql.UUID(as_uuid=True), primary_key=True),
        sa.Column(
            "mandate_id",
            postgresql.UUID(as_uuid=True),
            sa.ForeignKey("search_mandates.id", ondelete="CASCADE"),
            nullable=False,
        ),
        sa.Column(
            "property_id",
            postgresql.UUID(as_uuid=True),
            sa.ForeignKey("properties.id", ondelete="CASCADE"),
            nullable=False,
        ),
        sa.Column("channel", sa.String(20), nullable=False),
        sa.Column("sent_at", sa.DateTime(timezone=True), nullable=False),
        sa.UniqueConstraint("mandate_id", "property_id", name="uq_mandate_alert_pair"),
    )
    op.create_index("ix_mandate_alerts_mandate_id", "mandate_alerts", ["mandate_id"])
    op.create_index("ix_mandate_alerts_property_id", "mandate_alerts", ["property_id"])


def downgrade() -> None:
    op.drop_index("ix_mandate_alerts_property_id", table_name="mandate_alerts")
    op.drop_index("ix_mandate_alerts_mandate_id", table_name="mandate_alerts")
    op.drop_table("mandate_alerts")
