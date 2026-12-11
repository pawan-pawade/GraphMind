"""Read and validate an entire manifest before projecting it into Relate."""

import hashlib
import json
from dataclasses import dataclass, field
from pathlib import Path, PureWindowsPath
from typing import TypeVar

from pydantic import ValidationError

from graphmind.models.source import (
    SOURCE_MODELS,
    Coverage,
    Manifest,
    ManifestFile,
    SourceEnvelope,
    SourceModel,
    SourceName,
    SourceRecord,
)


class SnapshotValidationError(ValueError):
    def __init__(self, code: str, file: str, message: str, record: str | None = None) -> None:
        self.code = code
        self.file = file
        self.record = record
        self.message = message
        location = file if record is None else f"{file} [{record}]"
        super().__init__(f"{location}: {message}")


@dataclass(frozen=True)
class ValidatedSource:
    file: str
    source_system: str
    source_kind: str
    observed_at: str
    records: tuple[SourceRecord, ...]


@dataclass(frozen=True)
class RecordOrigin:
    file: str
    source_system: str
    source_kind: str
    observed_at: str
    record_id: str


@dataclass(frozen=True)
class ValidatedSnapshot:
    manifest_path: Path
    manifest: Manifest
    sources: dict[SourceName, ValidatedSource]
    origins: dict[str, RecordOrigin] = field(default_factory=dict)

    @property
    def source_counts(self) -> dict[str, int]:
        return {name: len(source.records) for name, source in self.sources.items()}


REFERENCE_FIELDS: dict[str, SourceName] = {
    "owner_id": "owners",
    "capability_id": "capabilities",
    "control_id": "controls",
    "resource_id": "resources",
    "process_id": "processes",
    "application_id": "applications",
    "consumer_id": "applications",
    "provider_id": "applications",
    "source_application_id": "applications",
    "target_application_id": "applications",
}
UNIQUE_FIELDS: dict[SourceName, tuple[str, ...]] = {
    "application_capabilities": ("application_id", "capability_id", "role"),
    "application_resources": ("application_id", "resource_id"),
    "application_controls": ("application_id", "control_id", "scope"),
    "process_steps": ("process_id", "sequence"),
    "migration_options": ("source_application_id", "target_application_id"),
    "coverage": ("area",),
}

Model = TypeVar("Model", bound=SourceModel)


def _read_bytes(path: Path, file: str) -> bytes:
    try:
        return path.read_bytes()
    except OSError as error:
        raise SnapshotValidationError("FILE_UNREADABLE", file, str(error)) from error


def _json_object(pairs: list[tuple[str, object]]) -> dict[str, object]:
    result: dict[str, object] = {}
    for key, value in pairs:
        if key in result:
            raise ValueError(f"duplicate JSON key {key!r}")
        result[key] = value
    return result


def _reject_nonfinite(value: str) -> None:
    raise ValueError(f"invalid JSON number {value}")


def _read_json(raw: bytes, file: str) -> object:
    try:
        return json.loads(raw, object_pairs_hook=_json_object, parse_constant=_reject_nonfinite)
    except (ValueError, RecursionError) as error:
        raise SnapshotValidationError("INVALID_JSON", file, str(error)) from error


def _model(
    cls: type[Model], raw: object, file: str, record: str | None = None
) -> Model:
    try:
        return cls.model_validate(raw)
    except ValidationError as error:
        details = []
        for issue in error.errors(include_input=False, include_url=False):
            field = ".".join(map(str, issue["loc"])) or "record"
            details.append(f"{field}: {issue['msg']}")
        raise SnapshotValidationError("INVALID_SCHEMA", file, ", ".join(details), record) from error


def _source_path(manifest_path: Path, entry: ManifestFile) -> Path:
    root = manifest_path.parent
    relative = Path(entry.path)
    windows_path = PureWindowsPath(entry.path)
    if relative.is_absolute() or windows_path.drive or windows_path.root:
        raise SnapshotValidationError(
            "INVALID_PATH", manifest_path.name, f"expected a relative path, got {entry.path!r}", entry.name
        )
    try:
        resolved = (root / relative).resolve()
    except (OSError, RuntimeError, ValueError) as error:
        raise SnapshotValidationError("INVALID_PATH", manifest_path.name, str(error), entry.name) from error
    if resolved == root or not resolved.is_relative_to(root):
        raise SnapshotValidationError(
            "INVALID_PATH", manifest_path.name, f"path escapes dataset root: {entry.path!r}", entry.name
        )
    return resolved


def _read_envelopes(manifest_path: Path, manifest: Manifest) -> dict[SourceName, tuple[str, SourceEnvelope]]:
    names = [entry.name for entry in manifest.files]
    missing = sorted(SOURCE_MODELS.keys() - set(names))
    if missing or len(names) != len(set(names)):
        raise SnapshotValidationError(
            "INVALID_MANIFEST",
            manifest_path.name,
            "expected each of the 13 sources exactly once"
            + (f" (missing: {', '.join(missing)})" if missing else " (duplicate source names)"),
        )

    envelopes = {}
    files = set()
    for entry in sorted(manifest.files, key=lambda item: item.name):
        path = _source_path(manifest_path, entry)
        file = path.relative_to(manifest_path.parent).as_posix()
        if file in files or path == manifest_path:
            raise SnapshotValidationError(
                "INVALID_PATH", manifest_path.name, f"source path is already used: {file}", entry.name
            )
        files.add(file)
        raw = _read_bytes(path, file)
        if hashlib.sha256(raw).hexdigest() != entry.sha256:
            raise SnapshotValidationError("CHECKSUM_MISMATCH", file, "SHA-256 differs from manifest")
        envelope = _model(SourceEnvelope, _read_json(raw, file), file)
        if len(envelope.records) != entry.record_count:
            raise SnapshotValidationError(
                "COUNT_MISMATCH", file, f"expected {entry.record_count} records, got {len(envelope.records)}"
            )
        if envelope.dataset_id != manifest.dataset_id:
            raise SnapshotValidationError("DATASET_MISMATCH", file, "dataset_id differs from manifest")
        envelopes[entry.name] = (file, envelope)
    return envelopes


def _validate_records(
    manifest: Manifest, envelopes: dict[SourceName, tuple[str, SourceEnvelope]], origins: dict[str, RecordOrigin]
) -> dict[SourceName, ValidatedSource]:
    seen_ids: dict[str, str] = {}
    sources = {}
    for name, (file, envelope) in envelopes.items():
        records = []
        unique_fields = UNIQUE_FIELDS.get(name, ())
        seen_keys = set()
        for index, raw in enumerate(envelope.records):
            raw_id = raw.get("id") if isinstance(raw, dict) else None
            origin = origins.get(raw_id) if isinstance(raw_id, str) else None
            record_file = origin.file if origin else file
            record = _model(SOURCE_MODELS[name], raw, record_file, str(raw_id or f"records[{index}]"))
            if record.id in seen_ids:
                raise SnapshotValidationError(
                    "DUPLICATE_ID", file, f"ID also occurs in {seen_ids[record.id]}", record.id
                )
            if record.id == manifest.snapshot_id:
                raise SnapshotValidationError("DUPLICATE_ID", file, "ID is also the snapshot ID", record.id)
            seen_ids[record.id] = file

            if unique_fields:
                key = tuple(getattr(record, field) for field in unique_fields)
                if key in seen_keys:
                    raise SnapshotValidationError(
                        "DUPLICATE_MAPPING", file, f"duplicate values for {', '.join(unique_fields)}", record.id
                    )
                seen_keys.add(key)
            if isinstance(record, Coverage) and record.as_of != manifest.as_of:
                raise SnapshotValidationError("STALE_COVERAGE", file, "as_of differs from snapshot", record.id)
            records.append(record)

        sources[name] = ValidatedSource(
            file,
            envelope.source_system,
            envelope.source_kind,
            envelope.observed_at,
            tuple(sorted(records, key=lambda record: record.id)),
        )
    return sources


def _validate_references(sources: dict[SourceName, ValidatedSource], origins: dict[str, RecordOrigin]) -> None:
    ids = {name: {record.id for record in source.records} for name, source in sources.items()}
    for source in sources.values():
        for record in source.records:
            for field, target in REFERENCE_FIELDS.items():
                value = getattr(record, field, None)
                if value is not None and value not in ids[target]:
                    origin = origins.get(record.id)
                    raise SnapshotValidationError(
                        "DANGLING_REFERENCE", origin.file if origin else source.file,
                        f"{field} {value!r} is absent from {target}", record.id
                    )


def validate_envelopes(
    manifest_path: Path, manifest: Manifest, envelopes: dict[SourceName, tuple[str, SourceEnvelope]],
    *, origins: dict[str, RecordOrigin] | None = None,
) -> ValidatedSnapshot:
    """Validate every record and join in an assembled snapshot."""
    origins = origins or {}
    sources = _validate_records(manifest, envelopes, origins)
    _validate_references(sources, origins)
    return ValidatedSnapshot(manifest_path, manifest, sources, origins)


def load_source_model(path: Path, model: type[Model]) -> Model:
    return _model(model, _read_json(_read_bytes(path, path.name), path.name), path.name)


def load_snapshot(manifest_path: Path) -> ValidatedSnapshot:
    """Validate all source files and joins, then return the typed snapshot."""
    try:
        path = manifest_path.resolve()
    except (OSError, RuntimeError, ValueError) as error:
        raise SnapshotValidationError("INVALID_PATH", str(manifest_path), str(error)) from error
    manifest = load_source_model(path, Manifest)
    envelopes = _read_envelopes(path, manifest)
    return validate_envelopes(path, manifest, envelopes)
