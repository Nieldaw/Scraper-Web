"""Coûts Apify par site : colonnes apify_usage.platform et apify_usage.items.

``platform`` (homegate, immoscout, comparis, immobilier_ch) distingue les sites qui partagent un
même acteur ; ``items`` (annonces reçues) donne le coût par annonce. Les lignes antérieures
restent à NULL (« non attribué » dans la page Coûts).

Revision ID: 20261204_0013
Revises: 20261202_0012
Create Date: 2026-12-04
"""

import sqlalchemy as sa
from alembic import op

revision = "20261204_0013"
down_revision = "20261202_0012"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.add_column("apify_usage", sa.Column("platform", sa.String(40), nullable=True))
    op.add_column("apify_usage", sa.Column("items", sa.Integer(), nullable=True))
    op.create_index("ix_apify_usage_platform", "apify_usage", ["platform"])


def downgrade() -> None:
    op.drop_index("ix_apify_usage_platform", table_name="apify_usage")
    op.drop_column("apify_usage", "items")
    op.drop_column("apify_usage", "platform")
