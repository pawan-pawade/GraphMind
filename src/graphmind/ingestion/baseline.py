"""Application entry points for the Phase 1 baseline and persistent health."""

from dataclasses import dataclass
from pathlib import Path

from graphmind.graph.relate import RelateGraph
from graphmind.graph.snapshots import GraphCounts, GraphStateError, SnapshotInfo, SnapshotRepository
from graphmind.ingestion.projection import project_snapshot
from graphmind.ingestion.validation import load_snapshot


@dataclass(frozen=True)
class IngestionReport:
    store_path: str
    snapshot: SnapshotInfo
    counts: GraphCounts
    created: bool


@dataclass(frozen=True)
class HealthReport:
    backend: str
    version: str
    store_path: str
    current_snapshot_id: str
    snapshot: SnapshotInfo
    counts: GraphCounts


def ingest_baseline(manifest_path: Path, store_path: Path) -> IngestionReport:
    snapshot = load_snapshot(manifest_path)
    root = snapshot.manifest_path.parent
    path = _resolve_store_path(store_path)
    inputs = [snapshot.manifest_path, *(root / source.file for source in snapshot.sources.values())]
    if any(source.is_relative_to(path) for source in inputs):
        raise GraphStateError("INVALID_STORE_PATH", "The Relate store path overlaps the source files")

    projection = project_snapshot(snapshot)
    with RelateGraph(path) as graph:
        info, counts, created = SnapshotRepository(graph).publish_baseline(projection)
    return IngestionReport(str(path), info, counts, created)


def graph_health(store_path: Path, snapshot_id: str | None = None) -> HealthReport:
    path = _resolve_store_path(store_path)
    with RelateGraph(path, read_only=True) as graph:
        repository = SnapshotRepository(graph)
        current = repository.select()
        selected = current if snapshot_id is None else repository.select(snapshot_id)
        counts = repository.counts(selected.snapshot_id)
    return HealthReport(graph.backend, graph.version, str(path), current.snapshot_id, selected, counts)


def _resolve_store_path(path: Path) -> Path:
    try:
        return path.resolve()
    except (OSError, RuntimeError, ValueError) as error:
        raise GraphStateError("INVALID_STORE_PATH", str(error)) from error
