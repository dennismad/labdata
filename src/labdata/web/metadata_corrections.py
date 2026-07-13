"""Typed metadata correction and append-only audit recording."""
from __future__ import annotations

from datetime import datetime
from typing import Literal

from sqlalchemy.dialects.postgresql import insert
from sqlalchemy.orm import Session

from labdata.db.models import FileMetadata, Instrument, MetadataRevision, Sample

MetadataKind = Literal["text", "integer", "numeric", "datetime"]


class CorrectionError(ValueError):
    """Raised when a requested correction is invalid."""


class UnchangedCorrectionError(CorrectionError):
    """Raised when a correction would not change the stored value."""


def metadata_kind(entry: FileMetadata) -> MetadataKind:
    parser_config = entry.file.parser_config
    if parser_config is not None:
        fields = parser_config.config_json.get("fields", [])
        if isinstance(fields, list):
            for field in fields:
                if not isinstance(field, dict) or field.get("key") != entry.key:
                    continue
                declared_type = field.get("type")
                if declared_type == "int":
                    return "integer"
                if declared_type == "float":
                    return "numeric"
                if declared_type == "datetime":
                    return "datetime"
    if entry.value_numeric is not None:
        return "numeric"
    if entry.value_datetime is not None:
        return "datetime"
    return "text"


def metadata_input_value(entry: FileMetadata) -> str:
    kind = metadata_kind(entry)
    if kind in {"integer", "numeric"}:
        if kind == "integer" and entry.value_numeric is not None:
            return str(int(entry.value_numeric))
        return str(entry.value_numeric)
    if kind == "datetime":
        assert entry.value_datetime is not None
        return entry.value_datetime.isoformat()
    return entry.value_text or ""


def apply_metadata_correction(
    session: Session,
    entry: FileMetadata,
    *,
    raw_value: str,
    reason: str,
    actor: str,
    request_id: str,
) -> MetadataRevision:
    """Validate, apply, and audit one correction in the current transaction."""
    normalized_reason = reason.strip()
    if len(normalized_reason) < 3:
        raise CorrectionError("A correction reason of at least 3 characters is required")

    kind = metadata_kind(entry)
    parsed = _parse_value(kind, raw_value)
    if entry.key in {"instrument_model", "sample_name"} and not str(parsed).strip():
        raise CorrectionError(f"{entry.key} cannot be empty")

    old_value = _value_payload(entry)
    new_value = _payload(kind, parsed)
    if old_value == new_value:
        raise UnchangedCorrectionError("The corrected value is unchanged")

    _assign_value(entry, kind, parsed)
    _sync_denormalized_value(session, entry, kind, parsed)
    revision = MetadataRevision(
        file_id=entry.file_id,
        metadata_id=entry.id,
        key=entry.key,
        old_value=old_value,
        new_value=new_value,
        reason=normalized_reason,
        actor=actor,
        request_id=request_id,
    )
    session.add(revision)
    session.flush()
    return revision


def _parse_value(kind: MetadataKind, raw_value: str) -> str | int | float | datetime:
    if kind == "text":
        return raw_value
    if kind == "integer":
        try:
            return int(raw_value.strip())
        except ValueError as exc:
            raise CorrectionError("Integer metadata requires a whole number") from exc
    if kind == "numeric":
        try:
            return float(raw_value.strip())
        except ValueError as exc:
            raise CorrectionError("Numeric metadata requires a valid number") from exc

    candidate = raw_value.strip()
    if candidate.endswith("Z"):
        candidate = f"{candidate[:-1]}+00:00"
    try:
        value = datetime.fromisoformat(candidate)
    except ValueError as exc:
        raise CorrectionError("Datetime metadata requires an ISO 8601 value") from exc
    if value.tzinfo is None:
        raise CorrectionError("Datetime metadata requires an explicit timezone")
    return value


def _value_payload(entry: FileMetadata) -> dict[str, object]:
    kind = metadata_kind(entry)
    value: object
    if kind in {"integer", "numeric"}:
        value = (
            int(entry.value_numeric)
            if kind == "integer" and entry.value_numeric is not None
            else entry.value_numeric
        )
    elif kind == "datetime":
        value = entry.value_datetime.isoformat() if entry.value_datetime else None
    else:
        value = entry.value_text
    return {"kind": kind, "value": value}


def _payload(
    kind: MetadataKind, value: str | int | float | datetime
) -> dict[str, object]:
    serialized: object = value.isoformat() if isinstance(value, datetime) else value
    return {"kind": kind, "value": serialized}


def _assign_value(
    entry: FileMetadata, kind: MetadataKind, value: str | int | float | datetime
) -> None:
    entry.value_text = value if kind == "text" and isinstance(value, str) else None
    entry.value_numeric = (
        value
        if kind in {"integer", "numeric"}
        and isinstance(value, (int, float))
        and not isinstance(value, bool)
        else None
    )
    entry.value_datetime = (
        value if kind == "datetime" and isinstance(value, datetime) else None
    )


def _sync_denormalized_value(
    session: Session,
    entry: FileMetadata,
    kind: MetadataKind,
    value: str | int | float | datetime,
) -> None:
    raw_file = entry.file
    if entry.key == "acquired_at" and kind == "datetime":
        assert isinstance(value, datetime)
        raw_file.acquired_at = value
    elif entry.key == "sample_name" and kind == "text":
        assert isinstance(value, str)
        if raw_file.samples:
            raw_file.samples[0].name = value
        else:
            session.add(Sample(file_id=raw_file.id, name=value, properties={}))
    elif entry.key == "instrument_model" and kind == "text":
        assert isinstance(value, str)
        vendor = raw_file.instrument.vendor if raw_file.instrument else "unknown"
        statement = (
            insert(Instrument)
            .values(vendor=vendor, model=value)
            .on_conflict_do_nothing(constraint="uq_instruments_vendor_model")
            .returning(Instrument.id)
        )
        instrument_id = session.execute(statement).scalar_one_or_none()
        if instrument_id is None:
            instrument_id = (
                session.query(Instrument.id)
                .filter_by(vendor=vendor, model=value)
                .scalar()
            )
        if instrument_id is None:
            raise CorrectionError("Could not synchronize the corrected instrument")
        raw_file.instrument_id = instrument_id
