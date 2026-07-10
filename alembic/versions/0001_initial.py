"""initial schema

Revision ID: 0001_initial
Revises:
Create Date: 2026-07-10
"""
from __future__ import annotations

from collections.abc import Sequence

import sqlalchemy as sa
from sqlalchemy.dialects import postgresql

from alembic import op

revision: str = "0001_initial"
down_revision: str | None = None
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    op.create_table(
        "parser_configs",
        sa.Column("id", sa.Integer(), primary_key=True),
        sa.Column("name", sa.String(length=200), nullable=False),
        sa.Column("format", sa.String(length=50), nullable=False),
        sa.Column("format_parser", sa.String(length=50), nullable=False),
        sa.Column("detection_json", postgresql.JSONB(astext_type=sa.Text()), nullable=False, server_default=sa.text("'{}'::jsonb")),
        sa.Column("config_json", postgresql.JSONB(astext_type=sa.Text()), nullable=False, server_default=sa.text("'{}'::jsonb")),
        sa.Column("version", sa.Integer(), nullable=False, server_default=sa.text("1")),
        sa.Column("created_at", sa.DateTime(timezone=True), server_default=sa.text("now()"), nullable=False),
        sa.UniqueConstraint("name", "version", name="uq_parser_configs_name_version"),
    )

    op.create_table(
        "instruments",
        sa.Column("id", sa.Integer(), primary_key=True),
        sa.Column("vendor", sa.String(length=100), nullable=False),
        sa.Column("model", sa.String(length=200), nullable=False),
        sa.Column("parser_config_id", sa.Integer(), sa.ForeignKey("parser_configs.id", ondelete="SET NULL"), nullable=True),
        sa.Column("created_at", sa.DateTime(timezone=True), server_default=sa.text("now()"), nullable=False),
        sa.UniqueConstraint("vendor", "model", name="uq_instruments_vendor_model"),
    )

    op.create_table(
        "ontology_terms",
        sa.Column("id", sa.Integer(), primary_key=True),
        sa.Column("ontology", sa.String(length=50), nullable=False),
        sa.Column("term_id", sa.String(length=100), nullable=False),
        sa.Column("label", sa.String(length=500), nullable=False),
        sa.Column("parent_id", sa.Integer(), sa.ForeignKey("ontology_terms.id", ondelete="SET NULL"), nullable=True),
        sa.Column("definition", sa.Text(), nullable=True),
        sa.UniqueConstraint("ontology", "term_id", name="uq_ontology_terms_ontology_term"),
    )

    op.create_table(
        "raw_files",
        sa.Column("id", sa.Integer(), primary_key=True),
        sa.Column("path", sa.String(length=1000), nullable=False),
        sa.Column("content_hash", sa.String(length=64), nullable=False, unique=True),
        sa.Column("size_bytes", sa.BigInteger(), nullable=False),
        sa.Column("file_format", sa.String(length=50), nullable=False),
        sa.Column("instrument_id", sa.Integer(), sa.ForeignKey("instruments.id", ondelete="SET NULL"), nullable=True),
        sa.Column("parser_config_id", sa.Integer(), sa.ForeignKey("parser_configs.id", ondelete="SET NULL"), nullable=True),
        sa.Column("acquired_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("ingested_at", sa.DateTime(timezone=True), server_default=sa.text("now()"), nullable=False),
    )
    op.create_index("ix_raw_files_instrument_id", "raw_files", ["instrument_id"])
    op.create_index("ix_raw_files_acquired_at", "raw_files", ["acquired_at"])

    op.create_table(
        "file_metadata",
        sa.Column("id", sa.Integer(), primary_key=True),
        sa.Column("file_id", sa.Integer(), sa.ForeignKey("raw_files.id", ondelete="CASCADE"), nullable=False),
        sa.Column("key", sa.String(length=200), nullable=False),
        sa.Column("value_text", sa.Text(), nullable=True),
        sa.Column("value_numeric", sa.Float(), nullable=True),
        sa.Column("value_datetime", sa.DateTime(timezone=True), nullable=True),
        sa.Column("ontology_term_id", sa.Integer(), sa.ForeignKey("ontology_terms.id", ondelete="SET NULL"), nullable=True),
    )
    op.create_index("ix_file_metadata_key_value", "file_metadata", ["key", "value_text"])
    op.create_index("ix_file_metadata_file_id", "file_metadata", ["file_id"])
    op.create_index("ix_file_metadata_ontology_term_id", "file_metadata", ["ontology_term_id"])

    op.create_table(
        "samples",
        sa.Column("id", sa.Integer(), primary_key=True),
        sa.Column("file_id", sa.Integer(), sa.ForeignKey("raw_files.id", ondelete="CASCADE"), nullable=False),
        sa.Column("name", sa.String(length=500), nullable=False),
        sa.Column("properties", postgresql.JSONB(astext_type=sa.Text()), nullable=False, server_default=sa.text("'{}'::jsonb")),
    )
    op.create_index("ix_samples_name", "samples", ["name"])


def downgrade() -> None:
    op.drop_index("ix_samples_name", table_name="samples")
    op.drop_table("samples")
    op.drop_index("ix_file_metadata_ontology_term_id", table_name="file_metadata")
    op.drop_index("ix_file_metadata_file_id", table_name="file_metadata")
    op.drop_index("ix_file_metadata_key_value", table_name="file_metadata")
    op.drop_table("file_metadata")
    op.drop_index("ix_raw_files_acquired_at", table_name="raw_files")
    op.drop_index("ix_raw_files_instrument_id", table_name="raw_files")
    op.drop_table("raw_files")
    op.drop_table("ontology_terms")
    op.drop_table("instruments")
    op.drop_table("parser_configs")
