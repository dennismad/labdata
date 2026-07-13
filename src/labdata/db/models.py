"""ORM models."""
from __future__ import annotations

from datetime import datetime

from sqlalchemy import (
    BigInteger,
    Computed,
    DateTime,
    ForeignKey,
    Index,
    Integer,
    String,
    Text,
    UniqueConstraint,
    func,
)
from sqlalchemy.dialects.postgresql import JSONB, TSVECTOR
from sqlalchemy.orm import Mapped, mapped_column, relationship

from labdata.db.base import Base


class ParserConfig(Base):
    __tablename__ = "parser_configs"
    __table_args__ = (UniqueConstraint("name", "version", name="uq_parser_configs_name_version"),)

    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    name: Mapped[str] = mapped_column(String(200), nullable=False)
    format: Mapped[str] = mapped_column(String(50), nullable=False)
    format_parser: Mapped[str] = mapped_column(String(50), nullable=False)
    detection_json: Mapped[dict] = mapped_column(JSONB, nullable=False, default=dict)
    config_json: Mapped[dict] = mapped_column(JSONB, nullable=False, default=dict)
    version: Mapped[int] = mapped_column(Integer, nullable=False, default=1)
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), server_default=func.now(), nullable=False
    )

    instruments: Mapped[list[Instrument]] = relationship(back_populates="parser_config")
    files: Mapped[list[RawFile]] = relationship(back_populates="parser_config")


class Instrument(Base):
    __tablename__ = "instruments"
    __table_args__ = (UniqueConstraint("vendor", "model", name="uq_instruments_vendor_model"),)

    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    vendor: Mapped[str] = mapped_column(String(100), nullable=False)
    model: Mapped[str] = mapped_column(String(200), nullable=False)
    parser_config_id: Mapped[int | None] = mapped_column(
        ForeignKey("parser_configs.id", ondelete="SET NULL"), nullable=True
    )
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), server_default=func.now(), nullable=False
    )

    parser_config: Mapped[ParserConfig | None] = relationship(back_populates="instruments")
    files: Mapped[list[RawFile]] = relationship(back_populates="instrument")


class OntologyTerm(Base):
    __tablename__ = "ontology_terms"
    __table_args__ = (UniqueConstraint("ontology", "term_id", name="uq_ontology_terms_ontology_term"),)

    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    ontology: Mapped[str] = mapped_column(String(50), nullable=False)
    term_id: Mapped[str] = mapped_column(String(100), nullable=False)
    label: Mapped[str] = mapped_column(String(500), nullable=False)
    parent_id: Mapped[int | None] = mapped_column(
        ForeignKey("ontology_terms.id", ondelete="SET NULL"), nullable=True
    )
    definition: Mapped[str | None] = mapped_column(Text, nullable=True)

    parent: Mapped[OntologyTerm | None] = relationship(
        "OntologyTerm", remote_side="OntologyTerm.id", backref="children"
    )
    metadata_values: Mapped[list[FileMetadata]] = relationship(back_populates="ontology_term")


class RawFile(Base):
    __tablename__ = "raw_files"
    __table_args__ = (
        Index("ix_raw_files_instrument_id", "instrument_id"),
        Index("ix_raw_files_acquired_at", "acquired_at"),
        Index("ix_raw_files_search_vector", "search_vector", postgresql_using="gin"),
    )

    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    path: Mapped[str] = mapped_column(String(1000), nullable=False)
    original_name: Mapped[str] = mapped_column(String(500), nullable=False)
    search_vector: Mapped[str] = mapped_column(
        TSVECTOR,
        Computed(
            "to_tsvector('simple', coalesce(original_name, '') || ' ' || "
            "coalesce(file_format, ''))",
            persisted=True,
        ),
        nullable=False,
    )
    content_hash: Mapped[str] = mapped_column(String(64), nullable=False, unique=True)
    size_bytes: Mapped[int] = mapped_column(BigInteger, nullable=False)
    file_format: Mapped[str] = mapped_column(String(50), nullable=False)
    instrument_id: Mapped[int | None] = mapped_column(
        ForeignKey("instruments.id", ondelete="SET NULL"), nullable=True
    )
    parser_config_id: Mapped[int | None] = mapped_column(
        ForeignKey("parser_configs.id", ondelete="SET NULL"), nullable=True
    )
    acquired_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    ingested_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), server_default=func.now(), nullable=False
    )

    instrument: Mapped[Instrument | None] = relationship(back_populates="files")
    parser_config: Mapped[ParserConfig | None] = relationship(back_populates="files")
    metadata_entries: Mapped[list[FileMetadata]] = relationship(
        back_populates="file", cascade="all, delete-orphan"
    )
    samples: Mapped[list[Sample]] = relationship(
        back_populates="file", cascade="all, delete-orphan"
    )
    extractions: Mapped[list[Extraction]] = relationship(
        "Extraction", back_populates="file", cascade="all, delete-orphan"
    )


class FileMetadata(Base):
    __tablename__ = "file_metadata"
    __table_args__ = (
        Index("ix_file_metadata_key_value", "key", "value_text"),
        Index("ix_file_metadata_file_id", "file_id"),
        Index("ix_file_metadata_ontology_term_id", "ontology_term_id"),
        Index(
            "ix_file_metadata_search_vector",
            "search_vector",
            postgresql_using="gin",
        ),
    )

    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    file_id: Mapped[int] = mapped_column(
        ForeignKey("raw_files.id", ondelete="CASCADE"), nullable=False
    )
    key: Mapped[str] = mapped_column(String(200), nullable=False)
    value_text: Mapped[str | None] = mapped_column(Text, nullable=True)
    value_numeric: Mapped[float | None] = mapped_column(nullable=True)
    value_datetime: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    search_vector: Mapped[str] = mapped_column(
        TSVECTOR,
        Computed("to_tsvector('simple', coalesce(value_text, ''))", persisted=True),
        nullable=False,
    )
    ontology_term_id: Mapped[int | None] = mapped_column(
        ForeignKey("ontology_terms.id", ondelete="SET NULL"), nullable=True
    )

    file: Mapped[RawFile] = relationship(back_populates="metadata_entries")
    ontology_term: Mapped[OntologyTerm | None] = relationship(back_populates="metadata_values")


class Sample(Base):
    __tablename__ = "samples"
    __table_args__ = (Index("ix_samples_name", "name"),)

    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    file_id: Mapped[int] = mapped_column(
        ForeignKey("raw_files.id", ondelete="CASCADE"), nullable=False
    )
    name: Mapped[str] = mapped_column(String(500), nullable=False)
    properties: Mapped[dict] = mapped_column(JSONB, nullable=False, default=dict)

    file: Mapped[RawFile] = relationship(back_populates="samples")


class Extraction(Base):
    """A summary or derived-data blob produced by an extractor.

    One row per (file, extractor, version). Old versions stick around
    so an extractor's shape can evolve without losing history.
    """

    __tablename__ = "extractions"
    __table_args__ = (
        UniqueConstraint("file_id", "extractor", "version", name="uq_extractions_file_ext_ver"),
        Index("ix_extractions_file_id", "file_id"),
        Index("ix_extractions_extractor", "extractor"),
        Index("ix_extractions_data_gin", "data", postgresql_using="gin"),
    )

    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    file_id: Mapped[int] = mapped_column(
        ForeignKey("raw_files.id", ondelete="CASCADE"), nullable=False
    )
    extractor: Mapped[str] = mapped_column(String(100), nullable=False)
    version: Mapped[int] = mapped_column(Integer, nullable=False, default=1)
    headline: Mapped[str | None] = mapped_column(String(200), nullable=True)
    data: Mapped[dict] = mapped_column(JSONB, nullable=False, default=dict)
    computed_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), server_default=func.now(), nullable=False
    )

    file: Mapped[RawFile] = relationship(back_populates="extractions")
