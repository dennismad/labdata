"""Database-backed cross-file analytics queries."""
from __future__ import annotations

from dataclasses import dataclass

from sqlalchemy import Float, and_, case, cast, func
from sqlalchemy.orm import Session

from labdata.db.models import Extraction, Instrument, RawFile


@dataclass(frozen=True)
class CatalogSummary:
    total_files: int
    total_bytes: int
    files_with_extractions: int
    extraction_rows: int
    format_count: int
    instrument_count: int


@dataclass(frozen=True)
class BreakdownRow:
    label: str
    file_count: int
    total_bytes: int
    extracted_files: int | None = None


@dataclass(frozen=True)
class MetricDefinition:
    id: str
    extractor: str
    key: str
    label: str
    unit: str


@dataclass(frozen=True)
class MetricSummary:
    id: str
    label: str
    unit: str
    file_count: int
    total: float
    average: float
    minimum: float
    maximum: float


@dataclass(frozen=True)
class AnalyticsSnapshot:
    catalog: CatalogSummary
    formats: list[BreakdownRow]
    instruments: list[BreakdownRow]
    metrics: list[MetricSummary]


METRICS = (
    MetricDefinition("spectra", "spectrum_stats", "spectrum_count", "Spectra", "spectra"),
    MetricDefinition("mgf_peaks", "mgf_summary", "total_peak_count", "MGF peaks", "peaks"),
    MetricDefinition("proteins", "peptide_id_summary", "protein_count", "Proteins", "proteins"),
    MetricDefinition("peptides", "peptide_id_summary", "peptide_count", "Peptides", "peptides"),
    MetricDefinition("mztab_protein_rows", "mztab_summary", "protein_rows", "mzTab protein rows", "rows"),
    MetricDefinition("jcamp_points", "jcamp_summary", "data_points", "JCAMP data points", "points"),
    MetricDefinition("chromatography_scans", "netcdf_summary", "scan_count", "Chromatography scans", "scans"),
    MetricDefinition("flow_events", "fcs_summary", "event_count", "Flow events", "events"),
    MetricDefinition("imaging_pixels", "pixel_extent", "pixel_count", "Imaging pixels", "pixels"),
)
METRICS_BY_ID = {metric.id: metric for metric in METRICS}


def analytics_snapshot(session: Session) -> AnalyticsSnapshot:
    """Build a compact analytics snapshot using database-side aggregation."""
    catalog = _catalog_summary(session)
    return AnalyticsSnapshot(
        catalog=catalog,
        formats=_format_breakdown(session),
        instruments=_instrument_breakdown(session),
        metrics=_metric_summaries(session),
    )


def _catalog_summary(session: Session) -> CatalogSummary:
    total_files, total_bytes, format_count, instrument_count = session.query(
        func.count(RawFile.id),
        func.coalesce(func.sum(RawFile.size_bytes), 0),
        func.count(func.distinct(RawFile.file_format)),
        func.count(func.distinct(RawFile.instrument_id)),
    ).one()
    files_with_extractions = (
        session.query(func.count(func.distinct(Extraction.file_id))).scalar() or 0
    )
    extraction_rows = session.query(func.count(Extraction.id)).scalar() or 0
    return CatalogSummary(
        total_files=int(total_files),
        total_bytes=int(total_bytes),
        files_with_extractions=int(files_with_extractions),
        extraction_rows=int(extraction_rows),
        format_count=int(format_count),
        instrument_count=int(instrument_count),
    )


def _format_breakdown(session: Session) -> list[BreakdownRow]:
    extracted = session.query(Extraction.file_id).distinct().subquery()
    rows = (
        session.query(
            RawFile.file_format,
            func.count(RawFile.id),
            func.coalesce(func.sum(RawFile.size_bytes), 0),
            func.count(extracted.c.file_id),
        )
        .outerjoin(extracted, extracted.c.file_id == RawFile.id)
        .group_by(RawFile.file_format)
        .order_by(func.count(RawFile.id).desc(), RawFile.file_format)
        .all()
    )
    return [
        BreakdownRow(
            label=file_format,
            file_count=int(file_count),
            total_bytes=int(total_bytes),
            extracted_files=int(extracted_files),
        )
        for file_format, file_count, total_bytes, extracted_files in rows
    ]


def _instrument_breakdown(session: Session) -> list[BreakdownRow]:
    rows = (
        session.query(
            Instrument.vendor,
            Instrument.model,
            func.count(RawFile.id),
            func.coalesce(func.sum(RawFile.size_bytes), 0),
        )
        .join(RawFile, RawFile.instrument_id == Instrument.id)
        .group_by(Instrument.id)
        .order_by(func.count(RawFile.id).desc(), Instrument.vendor, Instrument.model)
        .all()
    )
    return [
        BreakdownRow(
            label=f"{vendor} {model}",
            file_count=int(file_count),
            total_bytes=int(total_bytes),
        )
        for vendor, model, file_count, total_bytes in rows
    ]


def _metric_summaries(session: Session) -> list[MetricSummary]:
    latest = (
        session.query(
            Extraction.file_id.label("file_id"),
            Extraction.extractor.label("extractor"),
            func.max(Extraction.version).label("version"),
        )
        .group_by(Extraction.file_id, Extraction.extractor)
        .subquery()
    )
    summaries: list[MetricSummary] = []
    for definition in METRICS:
        json_value = Extraction.data[definition.key]
        numeric_value = case(
            (func.jsonb_typeof(json_value) == "number", cast(json_value.astext, Float)),
            else_=None,
        )
        row = (
            session.query(
                func.count(numeric_value),
                func.coalesce(func.sum(numeric_value), 0.0),
                func.coalesce(func.avg(numeric_value), 0.0),
                func.coalesce(func.min(numeric_value), 0.0),
                func.coalesce(func.max(numeric_value), 0.0),
            )
            .join(
                latest,
                and_(
                    latest.c.file_id == Extraction.file_id,
                    latest.c.extractor == Extraction.extractor,
                    latest.c.version == Extraction.version,
                ),
            )
            .filter(Extraction.extractor == definition.extractor)
            .one()
        )
        file_count = int(row[0])
        if not file_count:
            continue
        summaries.append(
            MetricSummary(
                id=definition.id,
                label=definition.label,
                unit=definition.unit,
                file_count=file_count,
                total=float(row[1]),
                average=float(row[2]),
                minimum=float(row[3]),
                maximum=float(row[4]),
            )
        )
    return summaries
