"""add indexed full-text search vectors

Revision ID: 0004_full_text_search
Revises: 0003_managed_storage
Create Date: 2026-07-13
"""
from __future__ import annotations

from collections.abc import Sequence

import sqlalchemy as sa
from sqlalchemy.dialects import postgresql

from alembic import op

revision: str = "0004_full_text_search"
down_revision: str | None = "0003_managed_storage"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    op.add_column(
        "raw_files",
        sa.Column(
            "search_vector",
            postgresql.TSVECTOR(),
            sa.Computed(
                "to_tsvector('simple', coalesce(original_name, '') || ' ' || "
                "coalesce(file_format, ''))",
                persisted=True,
            ),
            nullable=False,
        ),
    )
    op.create_index(
        "ix_raw_files_search_vector",
        "raw_files",
        ["search_vector"],
        unique=False,
        postgresql_using="gin",
    )
    op.add_column(
        "file_metadata",
        sa.Column(
            "search_vector",
            postgresql.TSVECTOR(),
            sa.Computed(
                "to_tsvector('simple', coalesce(value_text, ''))",
                persisted=True,
            ),
            nullable=False,
        ),
    )
    op.create_index(
        "ix_file_metadata_search_vector",
        "file_metadata",
        ["search_vector"],
        unique=False,
        postgresql_using="gin",
    )


def downgrade() -> None:
    op.drop_index("ix_file_metadata_search_vector", table_name="file_metadata")
    op.drop_column("file_metadata", "search_vector")
    op.drop_index("ix_raw_files_search_vector", table_name="raw_files")
    op.drop_column("raw_files", "search_vector")
