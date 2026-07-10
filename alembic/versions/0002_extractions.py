"""add extractions table

Revision ID: 0002_extractions
Revises: 0001_initial
Create Date: 2026-07-10
"""
from __future__ import annotations

from collections.abc import Sequence

import sqlalchemy as sa
from sqlalchemy.dialects import postgresql

from alembic import op

revision: str = "0002_extractions"
down_revision: str | None = "0001_initial"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    op.create_table(
        "extractions",
        sa.Column("id", sa.Integer(), primary_key=True),
        sa.Column("file_id", sa.Integer(), sa.ForeignKey("raw_files.id", ondelete="CASCADE"), nullable=False),
        sa.Column("extractor", sa.String(length=100), nullable=False),
        sa.Column("version", sa.Integer(), nullable=False, server_default=sa.text("1")),
        sa.Column("headline", sa.String(length=200), nullable=True),
        sa.Column("data", postgresql.JSONB(astext_type=sa.Text()), nullable=False, server_default=sa.text("'{}'::jsonb")),
        sa.Column("computed_at", sa.DateTime(timezone=True), server_default=sa.text("now()"), nullable=False),
        sa.UniqueConstraint("file_id", "extractor", "version", name="uq_extractions_file_ext_ver"),
    )
    op.create_index("ix_extractions_file_id", "extractions", ["file_id"])
    op.create_index("ix_extractions_extractor", "extractions", ["extractor"])
    # GIN index on data for JSONB containment queries (e.g. data @> '{...}').
    op.create_index(
        "ix_extractions_data_gin",
        "extractions",
        ["data"],
        postgresql_using="gin",
    )


def downgrade() -> None:
    op.drop_index("ix_extractions_data_gin", table_name="extractions")
    op.drop_index("ix_extractions_extractor", table_name="extractions")
    op.drop_index("ix_extractions_file_id", table_name="extractions")
    op.drop_table("extractions")
