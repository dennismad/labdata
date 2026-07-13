"""add append-only metadata correction history

Revision ID: 0006_metadata_revisions
Revises: 0005_ingestion_history
Create Date: 2026-07-13
"""
from __future__ import annotations

from collections.abc import Sequence

import sqlalchemy as sa
from sqlalchemy.dialects import postgresql

from alembic import op

revision: str = "0006_metadata_revisions"
down_revision: str | None = "0005_ingestion_history"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    op.create_table(
        "metadata_revisions",
        sa.Column("id", sa.Integer(), primary_key=True),
        sa.Column(
            "file_id",
            sa.Integer(),
            sa.ForeignKey("raw_files.id", ondelete="CASCADE"),
            nullable=False,
        ),
        sa.Column(
            "metadata_id",
            sa.Integer(),
            sa.ForeignKey("file_metadata.id", ondelete="SET NULL"),
            nullable=True,
        ),
        sa.Column("key", sa.String(length=200), nullable=False),
        sa.Column("old_value", postgresql.JSONB(astext_type=sa.Text()), nullable=False),
        sa.Column("new_value", postgresql.JSONB(astext_type=sa.Text()), nullable=False),
        sa.Column("reason", sa.Text(), nullable=False),
        sa.Column("actor", sa.String(length=200), nullable=False),
        sa.Column("request_id", sa.String(length=128), nullable=False),
        sa.Column(
            "created_at",
            sa.DateTime(timezone=True),
            server_default=sa.func.now(),
            nullable=False,
        ),
    )
    op.create_index(
        "ix_metadata_revisions_file_id", "metadata_revisions", ["file_id"]
    )
    op.create_index(
        "ix_metadata_revisions_metadata_id", "metadata_revisions", ["metadata_id"]
    )
    op.create_index(
        "ix_metadata_revisions_created_at", "metadata_revisions", ["created_at"]
    )


def downgrade() -> None:
    op.drop_table("metadata_revisions")
