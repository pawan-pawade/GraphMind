"""Persist and inspect snapshot-scoped facts using the Relate adapter."""

from dataclasses import dataclass

from graphmind.graph.relate import RelateGraph
from graphmind.ingestion.projection import NODE_LABELS, RELATIONSHIPS, Projection


class GraphStateError(RuntimeError):
    def __init__(self, code: str, message: str) -> None:
        self.code = code
        super().__init__(message)


@dataclass(frozen=True)
class SnapshotInfo:
    snapshot_id: str
    dataset_id: str
    as_of: str
    currency: str
    parent_snapshot_id: str | None
    is_current: bool
    manifest_sha256: str
    source_file_count: int
    source_record_count: int


@dataclass(frozen=True)
class GraphCounts:
    nodes: int
    relationships: int
    integrations: int
    active_integrations: int
    active_required_integrations: int


SNAPSHOT_FIELDS = """
RETURN snapshot.id AS snapshot_id, snapshot.dataset_id AS dataset_id,
       snapshot.as_of AS as_of, snapshot.currency AS currency,
       snapshot.parent_snapshot_id AS parent_snapshot_id,
       snapshot.is_current AS is_current, snapshot.manifest_sha256 AS manifest_sha256,
       snapshot.source_file_count AS source_file_count,
       snapshot.source_record_count AS source_record_count
LIMIT 2
"""
CURRENT_SNAPSHOT = "MATCH (snapshot:Snapshot {is_current: true}) " + SNAPSHOT_FIELDS
SNAPSHOT_BY_ID = "MATCH (snapshot:Snapshot {id: $snapshot_id, snapshot_id: $snapshot_id}) " + SNAPSHOT_FIELDS

NODE_WRITES = {
    label: f"""
    UNWIND $rows AS properties
    CREATE (node:{label}) SET node += properties
    RETURN count(node) AS created
    """
    for label in {*NODE_LABELS.values(), "Snapshot"}
}
RELATIONSHIP_WRITES = {
    kind: f"""
    UNWIND $rows AS row
    MATCH (start {{snapshot_id: $snapshot_id, id: row.start_id}}),
          (end {{snapshot_id: $snapshot_id, id: row.end_id}})
    CREATE (start)-[relationship:{kind}]->(end) SET relationship += row.properties
    RETURN count(relationship) AS created
    """
    for kind in {mapping.type for mappings in RELATIONSHIPS.values() for mapping in mappings}
}


class SnapshotRepository:
    def __init__(self, graph: RelateGraph) -> None:
        self._graph = graph

    def _find(self, snapshot_id: str | None) -> SnapshotInfo | None:
        rows = (
            self._graph.execute(CURRENT_SNAPSHOT)
            if snapshot_id is None
            else self._graph.execute(SNAPSHOT_BY_ID, {"snapshot_id": snapshot_id})
        )
        if len(rows) > 1:
            raise GraphStateError("AMBIGUOUS_SNAPSHOT", "Multiple snapshots match the selection")
        return SnapshotInfo(**rows[0]) if rows else None

    def select(self, snapshot_id: str | None = None) -> SnapshotInfo:
        """Resolve the current snapshot or select a specific snapshot by ID."""
        snapshot = self._find(snapshot_id)
        if snapshot is None:
            target = "current snapshot" if snapshot_id is None else f"snapshot {snapshot_id!r}"
            raise GraphStateError("SNAPSHOT_NOT_FOUND", f"No {target} exists in this store")
        return snapshot

    def baseline(self) -> SnapshotInfo:
        rows = self._graph.execute("MATCH (snapshot:Snapshot) WHERE snapshot.parent_snapshot_id IS NULL " + SNAPSHOT_FIELDS)
        if len(rows) != 1:
            raise GraphStateError("BASELINE_UNAVAILABLE", "The store must contain exactly one baseline snapshot.")
        return SnapshotInfo(**rows[0])

    def list(self) -> list[dict]:
        return self._graph.execute("""
            MATCH (s:Snapshot)
            RETURN s.id AS snapshot_id, s.as_of AS as_of, s.is_current AS is_current,
                   s.parent_snapshot_id AS parent_snapshot_id, s.change_id AS change_id,
                   s.coverage_assumption AS coverage_assumption, s.published_at AS published_at
            ORDER BY is_current DESC, published_at DESC, snapshot_id LIMIT 100
        """)

    def properties(self, snapshot_id: str) -> dict:
        rows = self._graph.execute(
            "MATCH (s:Snapshot {id: $id, snapshot_id: $id}) RETURN properties(s) AS snapshot LIMIT 2", {"id": snapshot_id},
        )
        if len(rows) != 1:
            raise GraphStateError("SNAPSHOT_NOT_FOUND", f"No unique snapshot {snapshot_id!r} exists in this store.")
        return rows[0]["snapshot"]

    def change(self, change_id: str) -> dict | None:
        rows = self._graph.execute(
            "MATCH (s:Snapshot {change_id: $id}) RETURN properties(s) AS snapshot LIMIT 2", {"id": change_id},
        )
        if len(rows) > 1:
            raise GraphStateError("CHANGE_ID_CONFLICT", "More than one snapshot has this change ID.")
        return rows[0]["snapshot"] if rows else None

    def select_current(self, snapshot_id: str) -> SnapshotInfo:
        """Switch the current pointer inside the caller's transaction."""
        current = self.select()
        if current.snapshot_id != snapshot_id:
            rows = self._graph.execute("""
                MATCH (previous:Snapshot {id: $old, snapshot_id: $old, is_current: true}),
                      (next:Snapshot {id: $new, snapshot_id: $new})
                SET previous.is_current = false, next.is_current = true
                RETURN count(next) AS selected
            """, {"old": current.snapshot_id, "new": snapshot_id})
            if rows[0]["selected"] != 1:
                raise GraphStateError("SNAPSHOT_SWITCH_FAILED", "Could not select the requested snapshot.")
        return self.select()

    def counts(self, snapshot_id: str) -> GraphCounts:
        parameters = {"snapshot_id": snapshot_id}
        nodes = self._graph.execute(
            "MATCH (n {snapshot_id: $snapshot_id}) WHERE NOT n:Assessment RETURN count(n) AS nodes", parameters
        )[0]
        relationships = self._graph.execute(
            """
            MATCH ({snapshot_id: $snapshot_id})-[r {snapshot_id: $snapshot_id}]->({snapshot_id: $snapshot_id})
            WHERE NOT type(r) IN ['ASSESSES', 'USES_SNAPSHOT']
            RETURN count(r) AS relationships
            """,
            parameters,
        )[0]
        integrations = self._graph.execute(
            """
            MATCH (i:Integration {snapshot_id: $snapshot_id})
            RETURN count(i) AS integrations,
                   count(CASE WHEN i.status = $active THEN 1 END) AS active_integrations,
                   count(CASE WHEN i.status = $active AND i.required THEN 1 END) AS active_required_integrations
            """,
            {**parameters, "active": "ACTIVE"},
        )[0]
        return GraphCounts(**nodes, **relationships, **integrations)

    def publish_baseline(self, projection: Projection) -> tuple[SnapshotInfo, GraphCounts, bool]:
        """Atomically publish a new baseline or verify an identical prior load."""
        with self._graph.transaction():
            snapshot = self._find(projection.snapshot_id)
            created = snapshot is None
            if snapshot is None:
                if self._graph.execute("MATCH (n) RETURN 1 AS present LIMIT 1"):
                    raise GraphStateError("STORE_NOT_EMPTY", "Baseline ingestion requires an empty store")
                self._write_projection(projection)
                snapshot = self.select(projection.snapshot_id)
            elif snapshot.manifest_sha256 != projection.manifest_sha256:
                raise GraphStateError(
                    "SNAPSHOT_CONFLICT", f"Snapshot {snapshot.snapshot_id!r} already has a different manifest"
                )

            counts = self.verify_projection(projection)

        return snapshot, counts, created

    def verify_projection(self, projection: Projection) -> GraphCounts:
        counts = self.counts(projection.snapshot_id)
        if counts.nodes != sum(map(len, projection.nodes.values())) or counts.relationships != sum(
            map(len, projection.relationships.values())
        ):
            raise GraphStateError("GRAPH_COUNT_MISMATCH", "Stored graph counts differ from the validated projection")
        return counts

    def write_child(self, projection: Projection) -> GraphCounts:
        """Write and verify a new child inside the caller's transaction."""
        if self._find(projection.snapshot_id) is not None:
            raise GraphStateError("SNAPSHOT_CONFLICT", f"Snapshot {projection.snapshot_id!r} already exists.")
        self._write_projection(projection)
        return self.verify_projection(projection)

    def _write_projection(self, projection: Projection) -> None:
        for label, rows in projection.nodes.items():
            created = self._graph.execute(NODE_WRITES[label], {"rows": rows})[0]["created"]
            if created != len(rows):
                raise GraphStateError("NODE_WRITE_MISMATCH", f"Created {created} of {len(rows)} {label} nodes")

        for kind, rows in projection.relationships.items():
            created = self._graph.execute(
                RELATIONSHIP_WRITES[kind], {"rows": rows, "snapshot_id": projection.snapshot_id}
            )[0]["created"]
            if created != len(rows):
                raise GraphStateError(
                    "RELATIONSHIP_WRITE_MISMATCH", f"Created {created} of {len(rows)} {kind} relationships"
                )
