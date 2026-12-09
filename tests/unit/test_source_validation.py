import hashlib
import json
import shutil
from pathlib import Path

import pytest

from graphmind.ingestion.validation import SnapshotValidationError, load_snapshot

DATA = Path(__file__).resolve().parents[2] / "data"


@pytest.fixture()
def manifest_path(tmp_path: Path) -> Path:
    return shutil.copytree(DATA, tmp_path / "data") / "manifest.json"


def _read(path: Path) -> dict:
    return json.loads(path.read_bytes())


def _write(path: Path, value: dict) -> None:
    path.write_text(json.dumps(value), encoding="utf-8")


def _update_source_checksum(manifest_path: Path, source_file: Path, count: int | None = None) -> None:
    manifest = _read(manifest_path)
    entry = next(entry for entry in manifest["files"] if entry["path"] == source_file.name)
    entry["sha256"] = hashlib.sha256(source_file.read_bytes()).hexdigest()
    if count is not None:
        entry["record_count"] = count
    _write(manifest_path, manifest)


def test_all_baseline_sources_parse_with_exact_counts() -> None:
    snapshot = load_snapshot(DATA / "manifest.json")

    assert snapshot.manifest.snapshot_id == "baseline-v1"
    assert len(snapshot.source_counts) == 13
    assert sum(snapshot.source_counts.values()) == 203
    assert snapshot.source_counts["integrations"] == 42


@pytest.mark.parametrize(
    ("source", "patch", "record_id", "code", "field"),
    [
        ("applications", {"annual_run_cost_usd": -1}, "A01", "INVALID_SCHEMA", "annual_run_cost_usd"),
        ("applications", {"annual_run_cost_usd": True}, "A01", "INVALID_SCHEMA", "annual_run_cost_usd"),
        ("applications", {"lifecycle": "UNSUPPORTED"}, "A01", "INVALID_SCHEMA", "lifecycle"),
        ("applications", {"id": "O01"}, "O01", "INVALID_SCHEMA", "id"),
        ("applications", {"aliases": ["Portal", "Portal"]}, "A01", "INVALID_SCHEMA", "aliases"),
        ("applications", {"extra": "unexpected"}, "A01", "INVALID_SCHEMA", "extra"),
        ("integrations", {"required": "true"}, "I001", "INVALID_SCHEMA", "required"),
        ("integrations", {"provider_id": "A999"}, "I001", "DANGLING_REFERENCE", "provider_id"),
        ("integrations", {"provider_id": "A01"}, "I001", "INVALID_SCHEMA", "provider_id"),
        ("process_steps", {"sequence": 0}, "S001", "INVALID_SCHEMA", "sequence"),
        ("coverage", {"as_of": "2026-12-01T00:00:00"}, "CV01", "INVALID_SCHEMA", "as_of"),
        ("coverage", {"as_of": "2026-12-02T00:00:00Z"}, "CV01", "STALE_COVERAGE", "as_of"),
        ("coverage", {"area": "unknown_area"}, "CV01", "INVALID_SCHEMA", "area"),
    ],
)
def test_rejects_invalid_records_with_file_and_id(
    manifest_path: Path, source: str, patch: dict, record_id: str, code: str, field: str
) -> None:
    source_file = manifest_path.with_name(f"{source}.json")
    envelope = _read(source_file)
    envelope["records"][0].update(patch)
    _write(source_file, envelope)
    _update_source_checksum(manifest_path, source_file)

    with pytest.raises(SnapshotValidationError) as raised:
        load_snapshot(manifest_path)

    assert raised.value.code == code
    assert raised.value.file == source_file.name
    assert raised.value.record == record_id
    assert field in raised.value.message


@pytest.mark.parametrize("duplicate_id", [True, False], ids=["same-record-id", "same-mapping-key"])
def test_rejects_duplicate_ids_and_mapping_tuples(manifest_path: Path, duplicate_id: bool) -> None:
    source_file = manifest_path.with_name("application_capabilities.json")
    envelope = _read(source_file)
    copy = envelope["records"][0].copy()
    if not duplicate_id:
        copy["id"] = "AC999"
    envelope["records"].append(copy)
    _write(source_file, envelope)
    _update_source_checksum(manifest_path, source_file, len(envelope["records"]))

    with pytest.raises(SnapshotValidationError) as raised:
        load_snapshot(manifest_path)

    assert raised.value.code == ("DUPLICATE_ID" if duplicate_id else "DUPLICATE_MAPPING")
    assert raised.value.file == source_file.name
    assert raised.value.record == copy["id"]


def test_record_ids_are_unique_across_sources(manifest_path: Path) -> None:
    source_file = manifest_path.with_name("applications.json")
    envelope = _read(source_file)
    envelope["records"][0]["id"] = "AC001"
    _write(source_file, envelope)
    _update_source_checksum(manifest_path, source_file)

    with pytest.raises(SnapshotValidationError) as raised:
        load_snapshot(manifest_path)

    assert raised.value.code == "DUPLICATE_ID"
    assert raised.value.file == "applications.json"
    assert raised.value.record == "AC001"
    assert "application_capabilities.json" in raised.value.message


@pytest.mark.parametrize("fault", ["CHECKSUM_MISMATCH", "INVALID_JSON", "COUNT_MISMATCH"])
def test_rejects_invalid_source_files(manifest_path: Path, fault: str) -> None:
    source_file = manifest_path.with_name("owners.json")
    if fault == "CHECKSUM_MISMATCH":
        source_file.write_bytes(source_file.read_bytes() + b"\n")
    elif fault == "INVALID_JSON":
        source_file.write_bytes(b'{"records": [')
        _update_source_checksum(manifest_path, source_file)
    else:
        _update_source_checksum(manifest_path, source_file, count=1)

    with pytest.raises(SnapshotValidationError) as raised:
        load_snapshot(manifest_path)

    assert raised.value.code == fault
    assert raised.value.file == "owners.json"


@pytest.mark.parametrize("path_kind", ["absolute", "parent", "symlink", "null-byte"])
def test_rejects_paths_outside_the_dataset_root(manifest_path: Path, path_kind: str) -> None:
    external = manifest_path.parent.parent / "external.json"
    shutil.copyfile(manifest_path.with_name("applications.json"), external)
    manifest = _read(manifest_path)
    if path_kind == "absolute":
        manifest["files"][0]["path"] = str(external)
    elif path_kind == "parent":
        manifest["files"][0]["path"] = f"../{external.name}"
    elif path_kind == "symlink":
        link = manifest_path.with_name("link.json")
        link.symlink_to(external)
        manifest["files"][0]["path"] = link.name
    else:
        manifest["files"][0]["path"] = "applications\0.json"
    _write(manifest_path, manifest)

    with pytest.raises(SnapshotValidationError) as raised:
        load_snapshot(manifest_path)

    assert raised.value.code == "INVALID_PATH"
    assert raised.value.file == "manifest.json"
    assert raised.value.record == "applications"


def test_nullable_cost_and_unknown_scoped_control_are_valid(manifest_path: Path) -> None:
    source_file = manifest_path.with_name("applications.json")
    envelope = _read(source_file)
    envelope["records"][0]["annual_run_cost_usd"] = None
    _write(source_file, envelope)
    _update_source_checksum(manifest_path, source_file)

    snapshot = load_snapshot(manifest_path)

    assert snapshot.sources["applications"].records[0].model_dump()["annual_run_cost_usd"] is None
    assert any(
        record.model_dump()["implementation_status"] == "UNKNOWN"
        for record in snapshot.sources["application_controls"].records
    )
