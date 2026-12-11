"""Canonical node and relationship batches derived from a validated snapshot."""

import hashlib
import json
from collections import defaultdict
from dataclasses import dataclass
from typing import TypedDict

from graphmind.ingestion.validation import ValidatedSnapshot
from graphmind.models.source import SourceName

Properties = dict[str, str | int | bool | list[str] | None]


class RelationshipRow(TypedDict):
    start_id: str
    end_id: str
    properties: Properties


@dataclass(frozen=True)
class Projection:
    snapshot_id: str
    manifest_sha256: str
    nodes: dict[str, list[Properties]]
    relationships: dict[str, list[RelationshipRow]]


@dataclass(frozen=True)
class RelationshipMapping:
    type: str
    start_field: str
    end_field: str
    properties: tuple[str, ...] = ()


NODE_LABELS: dict[SourceName, str] = {
    "applications": "Application",
    "owners": "Owner",
    "capabilities": "Capability",
    "integrations": "Integration",
    "resources": "Resource",
    "controls": "Control",
    "processes": "BusinessProcess",
    "process_steps": "ProcessStep",
    "migration_options": "MigrationOption",
    "coverage": "Coverage",
}

RELATIONSHIPS: dict[SourceName, tuple[RelationshipMapping, ...]] = {
    "applications": (RelationshipMapping("OWNED_BY", "id", "owner_id"),),
    "processes": (RelationshipMapping("OWNED_BY", "id", "owner_id"),),
    "application_capabilities": (
        RelationshipMapping("SUPPORTS", "application_id", "capability_id", ("role", "status")),
    ),
    "integrations": (
        RelationshipMapping("USES_INTEGRATION", "consumer_id", "id"),
        RelationshipMapping("CONNECTS_TO", "id", "provider_id"),
        RelationshipMapping("OWNED_BY", "id", "owner_id"),
        RelationshipMapping("DEPENDS_ON", "consumer_id", "provider_id", ("status", "required", "integration_type")),
    ),
    "application_resources": (
        RelationshipMapping("RUNS_ON", "application_id", "resource_id", ("required", "status")),
    ),
    "application_controls": (
        RelationshipMapping("IMPLEMENTS", "application_id", "control_id", ("scope", "implementation_status", "status")),
    ),
    "process_steps": (
        RelationshipMapping("HAS_STEP", "process_id", "id"),
        RelationshipMapping("USES_APPLICATION", "id", "application_id", ("required", "status")),
    ),
    "migration_options": (
        RelationshipMapping("REPLACES_SOURCE", "id", "source_application_id"),
        RelationshipMapping("PROPOSES_TARGET", "id", "target_application_id"),
    ),
    "coverage": (RelationshipMapping("HAS_COVERAGE", "snapshot_id", "id"),),
}


def _canonical_json(value: object) -> str:
    return json.dumps(value, sort_keys=True, separators=(",", ":"), ensure_ascii=True)


def _provenance(
    snapshot: ValidatedSnapshot,
    *,
    file: str,
    record_id: str,
    source_system: str,
    source_kind: str,
    observed_at: str,
    record_json: str,
) -> Properties:
    snapshot_id = snapshot.manifest.snapshot_id
    return {
        "dataset_id": snapshot.manifest.dataset_id,
        "snapshot_id": snapshot_id,
        "source_file": file,
        "source_record_id": record_id,
        "source_system": source_system,
        "source_kind": source_kind,
        "observed_at": observed_at,
        "evidence_id": f"{snapshot_id}:{file}:{record_id}",
        "record_json": record_json,
    }


def project_snapshot(snapshot: ValidatedSnapshot) -> Projection:
    manifest = snapshot.manifest
    manifest_data = manifest.model_dump()
    manifest_data["files"].sort(key=lambda entry: entry["name"])
    manifest_json = _canonical_json(manifest_data)
    manifest_sha256 = hashlib.sha256(manifest_json.encode("utf-8")).hexdigest()
    nodes: dict[str, list[Properties]] = defaultdict(list)
    relationships: dict[str, list[RelationshipRow]] = defaultdict(list)

    nodes["Snapshot"].append({
        "id": manifest.snapshot_id,
        "as_of": manifest.as_of,
        "currency": manifest.currency,
        "parent_snapshot_id": None,
        "is_current": True,
        "manifest_sha256": manifest_sha256,
        "source_file_count": len(snapshot.sources),
        "source_record_count": sum(snapshot.source_counts.values()),
        **_provenance(
            snapshot,
            file=snapshot.manifest_path.name,
            record_id=manifest.snapshot_id,
            source_system="DEMO_MANIFEST",
            source_kind="SYNTHETIC",
            observed_at=manifest.as_of,
            record_json=manifest_json,
        ),
    })

    for name, source in snapshot.sources.items():
        for record in source.records:
            data = record.model_dump()
            origin = snapshot.origins.get(record.id)
            provenance = _provenance(
                snapshot,
                file=origin.file if origin else source.file,
                record_id=origin.record_id if origin else record.id,
                source_system=origin.source_system if origin else source.source_system,
                source_kind=origin.source_kind if origin else source.source_kind,
                observed_at=origin.observed_at if origin else source.observed_at,
                record_json=_canonical_json(data),
            )
            if label := NODE_LABELS.get(name):
                nodes[label].append({**data, **provenance})

            edge_values = {**data, "snapshot_id": manifest.snapshot_id}
            edge_identity = {"id": record.id, **provenance}
            if name == "integrations":
                edge_identity["integration_id"] = record.id
            for mapping in RELATIONSHIPS.get(name, ()):
                relationships[mapping.type].append({
                    "start_id": edge_values[mapping.start_field],
                    "end_id": edge_values[mapping.end_field],
                    "properties": {**edge_identity, **{key: data[key] for key in mapping.properties}},
                })

    return Projection(manifest.snapshot_id, manifest_sha256, dict(nodes), dict(relationships))
