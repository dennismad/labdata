"""store original filename for managed raw files

Revision ID: 0003_managed_storage
Revises: 0002_extractions
Create Date: 2026-07-13
"""
from __future__ import annotations

from collections.abc import Sequence

import sqlalchemy as sa

from alembic import op

revision: str = "0003_managed_storage"
down_revision: str | None = "0002_extractions"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    op.add_column(
        "raw_files",
        sa.Column("original_name", sa.String(length=500), nullable=True),
    )
    op.execute(
        "UPDATE raw_files "
        "SET original_name = regexp_replace(path, '^.*/', '') "
        "WHERE original_name IS NULL"
    )
    op.alter_column("raw_files", "original_name", nullable=False)


def downgrade() -> None:
    op.drop_column("raw_files", "original_name")
