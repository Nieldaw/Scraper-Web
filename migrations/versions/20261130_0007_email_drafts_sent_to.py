"""Destinataire des e-mails envoyés depuis /prospection (email_drafts.sent_to).

Revision ID: 20261130_0007
Revises: 20260528_0006
Create Date: 2026-11-30
"""

import sqlalchemy as sa
from alembic import op

revision = "20261130_0007"
down_revision = "20260528_0006"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.add_column("email_drafts", sa.Column("sent_to", sa.String(320), nullable=True))


def downgrade() -> None:
    op.drop_column("email_drafts", "sent_to")
