import json
import shutil
import subprocess
import sys
from dataclasses import replace
from pathlib import Path

import pytest

from graphmind.graph.relate import RelateGraph
from graphmind.graph.snapshots import GraphCounts, GraphStateError, SnapshotRepository
from graphmind.ingestion.baseline import graph_health, ingest_baseline
from graphmind.ingestion.projection import project_snapshot
from graphmind.ingestion.validation import load_snapshot

MANIFEST = Path(__file__).resolve().parents[2] / "data" / "manifest.json"
BASELINE = "baseline-v1"
BASELINE_COUNTS = GraphCounts(
    nodes=144, relationships=306, integrations=42, active_integrations=41, active_required_integrations=39
)


def test_baseline_is_idempotent_and_reopens_in_a_fresh_process(tmp_path: Path) -> None:
    store = tmp_path / "graph"

    first = ingest_baseline(MANIFEST, store)
    second = ingest_baseline(MANIFEST, store)

    assert first.created is True
    assert first.snapshot.snapshot_id == BASELINE
    assert first.snapshot.source_file_count == 13
    assert first.snapshot.source_record_count == 203
    assert first.snapshot.parent_snapshot_id is None
    assert first.counts == BASELINE_COUNTS
    assert second == replace(first, created=False)

    completed = subprocess.run(
        [sys.executable, "-m", "graphmind.cli", "health", "--store", str(store), "--snapshot", BASELINE],
        check=True,
        capture_output=True,
        text=True,
        timeout=10,
    )
    health = json.loads(completed.stdout)
    assert health["backend"] == "relate"
    assert health["version"] == "1.6.0"
    assert health["current_snapshot_id"] == health["snapshot"]["snapshot_id"] == BASELINE
    assert health["counts"] == {
        "nodes": 144, "relationships": 306, "integrations": 42,
        "active_integrations": 41, "active_required_integrations": 39,
    }
    assert graph_health(store).snapshot == first.snapshot
    with pytest.raises(GraphStateError) as raised:
        graph_health(store, "missing-snapshot")
    assert raised.value.code == "SNAPSHOT_NOT_FOUND"


def test_relate_projection_preserves_schema_parallel_edges_and_provenance(tmp_path: Path) -> None:
    store = tmp_path / "graph"
    ingest_baseline(MANIFEST, store)

    parameters = {"snapshot": BASELINE}
    with RelateGraph(store, read_only=True) as graph:
        relationships = graph.execute(
            """
            MATCH (a {snapshot_id: $snapshot})-[r {snapshot_id: $snapshot}]->(b {snapshot_id: $snapshot})
            RETURN labels(a)[0] AS start_label, type(r) AS relationship,
                   labels(b)[0] AS end_label, count(r) AS count
            """,
            parameters,
        )
        parallel = graph.execute(
            """
            MATCH (:Application {id: $consumer, snapshot_id: $snapshot})
                  -[r:DEPENDS_ON {snapshot_id: $snapshot}]->
                  (:Application {id: $provider, snapshot_id: $snapshot})
            RETURN r.integration_id AS id, r.required AS required, r.status AS status,
                   r.source_file AS file, r.source_system AS source_system,
                   r.source_kind AS source_kind, r.observed_at AS observed_at,
                   r.dataset_id AS dataset_id, r.evidence_id AS evidence, r.record_json AS record
            ORDER BY id
            """,
            {**parameters, "consumer": "A04", "provider": "A05"},
        )
        inactive = graph.execute(
            """
            MATCH ()-[r:DEPENDS_ON {snapshot_id: $snapshot, integration_id: $integration_id}]->()
            RETURN r.status AS status
            """,
            {**parameters, "integration_id": "I041"},
        )
        links = graph.execute(
            """
            MATCH ()-[r {snapshot_id: $snapshot, source_record_id: $integration_id}]->()
            RETURN type(r) AS kind, r.integration_id AS id ORDER BY kind
            """,
            {**parameters, "integration_id": "I011"},
        )
        application = graph.execute(
            """
            MATCH (n:Application {snapshot_id: $snapshot, id: $application_id})
            RETURN n.name AS name, n.aliases AS aliases, n.annual_run_cost_usd AS cost,
                   n.source_record_id AS source_record_id, n.record_json AS record
            """,
            {**parameters, "application_id": "A05"},
        )

    assert {(r["start_label"], r["relationship"], r["end_label"]): r["count"] for r in relationships} == {
        ("Application", "OWNED_BY", "Owner"): 20,
        ("BusinessProcess", "OWNED_BY", "Owner"): 6,
        ("Application", "SUPPORTS", "Capability"): 28,
        ("Application", "USES_INTEGRATION", "Integration"): 42,
        ("Integration", "CONNECTS_TO", "Application"): 42,
        ("Integration", "OWNED_BY", "Owner"): 42,
        ("Application", "DEPENDS_ON", "Application"): 42,
        ("Application", "RUNS_ON", "Resource"): 17,
        ("Application", "IMPLEMENTS", "Control"): 15,
        ("BusinessProcess", "HAS_STEP", "ProcessStep"): 17,
        ("ProcessStep", "USES_APPLICATION", "Application"): 17,
        ("MigrationOption", "REPLACES_SOURCE", "Application"): 3,
        ("MigrationOption", "PROPOSES_TARGET", "Application"): 3,
        ("Snapshot", "HAS_COVERAGE", "Coverage"): 12,
    }
    assert [r["id"] for r in parallel] == ["I011", "I039"]
    for row in parallel:
        assert row["required"] is True
        assert row["status"] == "ACTIVE"
        assert row["file"] == "integrations.json"
        assert row["source_system"] == "INTEGRATION_CATALOG"
        assert row["source_kind"] == "SYNTHETIC"
        assert row["observed_at"] == "2026-12-01T00:00:00Z"
        assert row["dataset_id"] == "graphmind-acme-v1"
        assert row["evidence"] == f"baseline-v1:integrations.json:{row['id']}"
        assert json.loads(row["record"])["provider_id"] == "A05"
    assert inactive == [{"status": "INACTIVE"}]
    assert links == [
        {"kind": kind, "id": "I011"} for kind in ("CONNECTS_TO", "DEPENDS_ON", "OWNED_BY", "USES_INTEGRATION")
    ]
    row, = application
    assert row["name"] == "Customer MDM"
    assert row["aliases"] == ["MDM", "Customer Master"]
    assert row["source_record_id"] == "A05"
    assert row["cost"] == json.loads(row["record"])["annual_run_cost_usd"]


def test_invalid_input_is_rejected_before_store_creation(tmp_path: Path) -> None:
    manifest = shutil.copytree(MANIFEST.parent, tmp_path / "data") / "manifest.json"
    store = tmp_path / "graph"
    source = manifest.with_name("owners.json")
    source.write_bytes(source.read_bytes() + b"\n")

    completed = subprocess.run(
        [sys.executable, "-m", "graphmind.cli", "ingest", "--manifest", str(manifest), "--store", str(store)],
        capture_output=True,
        text=True,
        timeout=10,
    )

    assert completed.returncode == 1
    assert json.loads(completed.stderr)["error"]["code"] == "CHECKSUM_MISMATCH"
    assert json.loads(completed.stderr)["error"]["file"] == "owners.json"
    assert not store.exists()


def test_conflicting_manifest_cannot_replace_published_snapshot(tmp_path: Path) -> None:
    manifest = shutil.copytree(MANIFEST.parent, tmp_path / "data") / "manifest.json"
    store = tmp_path / "graph"
    original = ingest_baseline(manifest, store)
    changed = json.loads(manifest.read_bytes())
    changed["description"] = "Different snapshot metadata under the same ID"
    manifest.write_text(json.dumps(changed), encoding="utf-8")

    with pytest.raises(GraphStateError) as raised:
        ingest_baseline(manifest, store)

    assert raised.value.code == "SNAPSHOT_CONFLICT"
    health = graph_health(store)
    assert health.snapshot == original.snapshot
    assert health.counts == original.counts


def test_publish_rolls_back_on_a_missing_graph_endpoint(tmp_path: Path) -> None:
    store = tmp_path / "graph"
    projection = project_snapshot(load_snapshot(MANIFEST))
    resource_edges = projection.relationships["RUNS_ON"]
    invalid = replace(projection, relationships={
        **projection.relationships,
        "RUNS_ON": [{**resource_edges[0], "end_id": "R-MISSING"}, *resource_edges[1:]],
    })

    with RelateGraph(store) as graph:
        with pytest.raises(GraphStateError) as raised:
            SnapshotRepository(graph).publish_baseline(invalid)
        assert raised.value.code == "RELATIONSHIP_WRITE_MISMATCH"

    with RelateGraph(store, read_only=True) as reopened:
        assert SnapshotRepository(reopened).counts(BASELINE) == GraphCounts(0, 0, 0, 0, 0)
        with pytest.raises(GraphStateError) as raised:
            SnapshotRepository(reopened).select()
        assert raised.value.code == "SNAPSHOT_NOT_FOUND"

    assert ingest_baseline(MANIFEST, store).counts == BASELINE_COUNTS
