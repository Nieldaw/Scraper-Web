"""Comptes utilisateurs (users) et propriétaire des mandats (search_mandates.user_id).

Préparation V4 (authentification, multi-utilisateurs). La colonne est facultative : les
mandats existants restent sans propriétaire (NULL) et l'application fonctionne comme avant.

Revision ID: 20261202_0012
Revises: 20261201_0011
Create Date: 2026-12-02
"""

import sqlalchemy as sa
from alembic import op
from sqlalchemy.dialects import postgresql

revision = "20261202_0012"
down_revision = "20261201_0011"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.create_table(
        "users",
        sa.Column("id", postgresql.UUID(as_uuid=True), primary_key=True),
        sa.Column("email", sa.String(320), nullable=False),
        sa.Column("display_name", sa.String(200), nullable=True),
        sa.Column("password_hash", sa.String(255), nullable=True),
        sa.Column("is_active", sa.Boolean(), nullable=False, server_default=sa.true()),
        sa.Column("is_admin", sa.Boolean(), nullable=False, server_default=sa.false()),
        sa.Column(
            "created_at", sa.DateTime(timezone=True), nullable=False, server_default=sa.func.now()
        ),
        sa.Column("last_login_at", sa.DateTime(timezone=True), nullable=True),
    )
    op.create_index("ix_users_email", "users", ["email"], unique=True)
    op.add_column(
        "search_mandates",
        sa.Column(
            "user_id",
            postgresql.UUID(as_uuid=True),
            sa.ForeignKey("users.id", ondelete="SET NULL", name="fk_search_mandates_user_id"),
            nullable=True,
        ),
    )
    op.create_index("ix_search_mandates_user_id", "search_mandates", ["user_id"])


def downgrade() -> None:
    op.drop_index("ix_search_mandates_user_id", table_name="search_mandates")
    op.drop_constraint("fk_search_mandates_user_id", "search_mandates", type_="foreignkey")
    op.drop_column("search_mandates", "user_id")
    op.drop_index("ix_users_email", table_name="users")
    op.drop_table("users")
