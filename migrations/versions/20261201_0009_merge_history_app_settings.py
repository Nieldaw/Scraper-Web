"""Historique des fusions de doublons (merge_history) et préférences (app_settings).

Revision ID: 20261201_0009
Revises: 20261130_0008
Create Date: 2026-12-01
"""

import sqlalchemy as sa
from alembic import op
from sqlalchemy.dialects import postgresql

revision = "20261201_0009"
down_revision = "20261130_0008"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.create_table(
        "merge_history",
        sa.Column("id", postgresql.UUID(as_uuid=True), primary_key=True),
        sa.Column("merged_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("kept_property_id", postgresql.UUID(as_uuid=True), nullable=False),
        sa.Column("merged_property_id", postgresql.UUID(as_uuid=True), nullable=False),
        sa.Column("score", sa.Integer(), nullable=True),
        sa.Column("kept_title", sa.Text(), nullable=True),
        sa.Column("merged_title", sa.Text(), nullable=True),
        sa.Column("merged_snapshot", postgresql.JSONB(), nullable=False),
        sa.Column("kept_before", postgresql.JSONB(), nullable=False),
        sa.Column("moved", postgresql.JSONB(), nullable=False),
        sa.Column("undone_at", sa.DateTime(timezone=True), nullable=True),
    )
    op.create_index("ix_merge_history_merged_at", "merge_history", ["merged_at"])
    op.create_index("ix_merge_history_kept_property_id", "merge_history", ["kept_property_id"])
    op.create_index("ix_merge_history_merged_property_id", "merge_history", ["merged_property_id"])
    op.create_table(
        "app_settings",
        sa.Column("id", sa.Integer(), primary_key=True),
        sa.Column("collect_time", sa.String(5), nullable=True),
        sa.Column("notification_email", sa.String(320), nullable=True),
        sa.Column("last_scheduled_run_on", sa.Date(), nullable=True),
        sa.Column("updated_at", sa.DateTime(timezone=True), nullable=False),
    )


def downgrade() -> None:
    op.drop_table("app_settings")
    op.drop_index("ix_merge_history_merged_property_id", table_name="merge_history")
    op.drop_index("ix_merge_history_kept_property_id", table_name="merge_history")
    op.drop_index("ix_merge_history_merged_at", table_name="merge_history")
    op.drop_table("merge_history")
