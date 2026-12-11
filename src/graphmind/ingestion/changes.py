"""Validate and atomically apply local synthetic integration deltas."""

import hashlib
import json
from dataclasses import dataclass
from datetime import UTC, datetime
from pathlib import Path
from typing import Literal

from graphmind.graph.relate import RelateGraph
from graphmind.graph.snapshots import GraphCounts, GraphStateError, SnapshotInfo, SnapshotRepository
from graphmind.ingestion.baseline import _resolve_store_path
from graphmind.ingestion.projection import NODE_LABELS, RELATIONSHIPS, Projection, project_snapshot
from graphmind.ingestion.validation import RecordOrigin, SnapshotValidationError, load_source_model, validate_envelopes
from graphmind.models.changes import ChangeBatch, UpdateIntegration
from graphmind.models.serialization import canonical_json
from graphmind.models.source import Manifest, SourceEnvelope

COVERAGE_ASSUMPTION = "Coverage declarations are carried forward under the assumption that this synthetic integration delta is complete."

_SOURCE_QUERIES = {
    name: f"MATCH (r:{label} {{snapshot_id: $snapshot}}) RETURN properties(r) AS record ORDER BY r.id LIMIT $limit"
    for name, label in NODE_LABELS.items()
}
_SOURCE_QUERIES.update({
    name: f"MATCH ()-[r:{mappings[0].type} {{snapshot_id: $snapshot}}]->() RETURN properties(r) AS record ORDER BY r.id LIMIT $limit"
    for name, mappings in RELATIONSHIPS.items() if name not in NODE_LABELS
})


@dataclass(frozen=True)
class ChangeResult:
    status: Literal["APPLIED", "ALREADY_APPLIED", "REACTIVATED"]
    change_id: str
    snapshot: SnapshotInfo
    counts: GraphCounts
    coverage_assumption: str


def _sha256(value: str) -> str:
    return hashlib.sha256(value.encode("utf-8")).hexdigest()


def _make_projection(graph: RelateGraph, parent: dict, change: ChangeBatch, file: str, payload: str) -> Projection:
    manifest = Manifest.model_validate_json(parent.get("source_manifest_json", parent["record_json"]))
    envelopes = {}
    origins = {}
    for entry in manifest.files:
        rows = graph.execute(_SOURCE_QUERIES[entry.name], {"snapshot": manifest.snapshot_id, "limit": entry.record_count + 1})
        if len(rows) != entry.record_count:
            raise GraphStateError("SOURCE_COUNT_MISMATCH", f"Persisted source {entry.name} differs from its manifest.")
        records = []
        for row in rows:
            values = row["record"]
            record = json.loads(values["record_json"])
            records.append(record)
            origins[record["id"]] = RecordOrigin(
                values["source_file"], values["source_system"], values["source_kind"],
                values["observed_at"], values["source_record_id"],
            )
        envelopes[entry.name] = SourceEnvelope(
            dataset_id=manifest.dataset_id, source_system="GRAPHMIND_SNAPSHOT", source_kind="SYNTHETIC",
            observed_at=manifest.as_of, records=records,
        )

    integrations = {record["id"]: record for record in envelopes["integrations"].records}
    for operation in change.operations:
        if isinstance(operation, UpdateIntegration):
            record_id = operation.id
            if record_id not in integrations:
                raise SnapshotValidationError("RECORD_NOT_FOUND", file, "Integration to update does not exist.", record_id)
            integrations[record_id] = {**integrations[record_id], **operation.set}
        else:
            record_id = operation.record.id
            if record_id in origins:
                raise SnapshotValidationError("DUPLICATE_ID", file, "Inserted record ID already exists.", record_id)
            integrations[record_id] = operation.record.model_dump()
        origins[record_id] = RecordOrigin(file, "DEMO_CHANGE", "SYNTHETIC", change.observed_at, record_id)

    envelopes["integrations"] = envelopes["integrations"].model_copy(update={
        "records": [integrations[key] for key in sorted(integrations)], "observed_at": change.observed_at,
    })
    envelopes["coverage"] = envelopes["coverage"].model_copy(update={
        "records": [{**record, "as_of": change.observed_at} for record in envelopes["coverage"].records],
    })
    modified = {"integrations", "coverage"}
    files = [entry if entry.name not in modified else entry.model_copy(update={
        "record_count": len(envelopes[entry.name].records), "sha256": _sha256(canonical_json(envelopes[entry.name].model_dump())),
    }) for entry in manifest.files]
    next_manifest = manifest.model_copy(update={"snapshot_id": change.new_snapshot_id, "as_of": change.observed_at, "files": files})
    validated = validate_envelopes(
        Path(file), next_manifest, {entry.name: (entry.path, envelopes[entry.name]) for entry in files}, origins=origins,
    )
    projection = project_snapshot(validated)
    snapshot = projection.nodes["Snapshot"][0]
    snapshot.update({
        "parent_snapshot_id": manifest.snapshot_id, "is_current": False, "change_id": change.change_id,
        "change_sha256": _sha256(payload), "published_at": datetime.now(UTC).isoformat(),
        "coverage_assumption": COVERAGE_ASSUMPTION, "source_manifest_json": snapshot["record_json"],
        "source_system": "DEMO_CHANGE", "source_record_id": change.change_id, "record_json": payload,
        "evidence_id": f"{change.new_snapshot_id}:{file}:{change.change_id}",
    })
    return projection


def apply_change(store_path: Path, change_path: Path) -> ChangeResult:
    change = load_source_model(change_path, ChangeBatch)
    payload = canonical_json(change.model_dump())
    with RelateGraph(_resolve_store_path(store_path)) as graph, graph.transaction():
        repository = SnapshotRepository(graph)
        current = repository.select()
        previous = repository.change(change.change_id)
        if previous and previous.get("change_sha256") != _sha256(payload):
            raise GraphStateError("CHANGE_ID_CONFLICT", "This change ID already has a different payload.")
        if previous and current.snapshot_id == previous["id"]:
            return ChangeResult("ALREADY_APPLIED", change.change_id, current, repository.counts(current.snapshot_id), COVERAGE_ASSUMPTION)
        if current.snapshot_id != change.base_snapshot_id:
            raise GraphStateError("STALE_BASE_SNAPSHOT", f"Change needs {change.base_snapshot_id!r}. Current snapshot is {current.snapshot_id!r}.")
        if datetime.fromisoformat(change.observed_at) < datetime.fromisoformat(current.as_of):
            raise SnapshotValidationError("STALE_CHANGE_DATE", change_path.name, "Change timestamp predates its base snapshot.")
        if previous:
            snapshot = repository.select_current(previous["id"])
            return ChangeResult("REACTIVATED", change.change_id, snapshot, repository.counts(snapshot.snapshot_id), COVERAGE_ASSUMPTION)

        projection = _make_projection(graph, repository.properties(current.snapshot_id), change, change_path.name, payload)
        counts = repository.write_child(projection)
        snapshot = repository.select_current(change.new_snapshot_id)
        return ChangeResult("APPLIED", change.change_id, snapshot, counts, COVERAGE_ASSUMPTION)


def reset_demo(store_path: Path, *, confirmed: bool) -> SnapshotInfo:
    if confirmed is not True:
        raise GraphStateError("CONFIRMATION_REQUIRED", "Explicit confirmation is required to select the baseline.")
    with RelateGraph(_resolve_store_path(store_path)) as graph, graph.transaction():
        repository = SnapshotRepository(graph)
        return repository.select_current(repository.baseline().snapshot_id)
