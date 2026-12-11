"""Immutable assessment history and its snapshot and target links."""

import json
from dataclasses import dataclass
from typing import Any

from graphmind.graph.relate import RelateGraph
from graphmind.graph.snapshots import GraphStateError, SnapshotRepository
from graphmind.models.serialization import canonical_json


@dataclass(frozen=True)
class AssessmentRecord:
    assessment_id: str
    snapshot_id: str
    rule_version: str
    created_at: str
    analysis_type: str
    status: str
    inputs: dict[str, Any]
    result: dict[str, Any]
    tool_trace: list[dict[str, Any]]


class AssessmentRepository:
    def __init__(self, graph: RelateGraph) -> None:
        self.graph = graph

    def get(self, assessment_id: str) -> AssessmentRecord:
        rows = self.graph.execute(
            "MATCH (a:Assessment {assessment_id: $id}) RETURN properties(a) AS assessment LIMIT 2", {"id": assessment_id},
        )
        if len(rows) != 1:
            raise GraphStateError("ASSESSMENT_NOT_FOUND", "No unique assessment matched that ID.")
        a = rows[0]["assessment"]
        return AssessmentRecord(
            a["assessment_id"], a["snapshot_id"], a["rule_version"], a["created_at"], a["analysis_type"], a["status"],
            json.loads(a["inputs"]), json.loads(a["result"]), json.loads(a["tool_trace"]),
        )

    def list(self, snapshot_id: str | None = None, limit: int = 20) -> list[dict[str, object]]:
        if type(limit) is not int or not 1 <= limit <= 100:
            raise GraphStateError("INVALID_PARAMETERS", "Assessment history limit must be between 1 and 100.")
        return self.graph.execute(
            """
            MATCH (a:Assessment)
            WHERE $snapshot IS NULL OR a.snapshot_id = $snapshot
            RETURN a.assessment_id AS assessment_id, a.snapshot_id AS snapshot_id, a.rule_version AS rule_version,
                   a.created_at AS created_at, a.analysis_type AS analysis_type, a.status AS status,
                   a.execution_mode AS execution_mode
            ORDER BY created_at DESC, assessment_id LIMIT $limit
            """,
            {"snapshot": snapshot_id, "limit": limit},
        )

    def has_resume(self, assessment_id: str) -> bool:
        return bool(self.graph.execute(
            "MATCH (a:Assessment {resumed_from: $id}) RETURN a.id AS id LIMIT 1", {"id": assessment_id},
        ))

    def save(self, inputs: dict, result: dict, *, resumed_from: str | None = None) -> None:
        assessment_id = result["assessment_id"]
        snapshot_id = result["snapshot_id"]
        targets = sorted({item["id"] for item in result["resolved_entities"]})
        if any(
            record["snapshot_id"] != snapshot_id or not record["evidence_id"].startswith(f"{snapshot_id}:")
            for record in result["evidence"]
        ):
            raise GraphStateError("SNAPSHOT_MISMATCH", "Assessment evidence must use its pinned snapshot.")

        with self.graph.transaction():
            snapshot = SnapshotRepository(self.graph).select(snapshot_id)
            if resumed_from:
                if self.has_resume(resumed_from):
                    raise GraphStateError("CLARIFICATION_USED", "This clarification already has a reply.")
                parent = self.get(resumed_from)
                if parent.snapshot_id != snapshot_id or parent.status != "NEEDS_CLARIFICATION":
                    raise GraphStateError("INVALID_CLARIFICATION", "The original assessment cannot be resumed.")
            if self.graph.execute(
                "MATCH (a:Assessment {assessment_id: $id}) RETURN a.id AS id LIMIT 1", {"id": assessment_id},
            ):
                raise GraphStateError("ASSESSMENT_EXISTS", "An assessment with this ID already exists.")

            provenance = {
                "dataset_id": snapshot.dataset_id, "snapshot_id": snapshot_id, "source_system": "GraphMind",
                "source_kind": "DERIVED", "source_file": "assessments", "source_record_id": assessment_id,
                "observed_at": result["created_at"],
            }
            properties = {
                **provenance, "id": assessment_id, "assessment_id": assessment_id,
                "rule_version": result["rule_version"], "created_at": result["created_at"],
                "analysis_type": result["analysis_type"], "status": result["execution_status"],
                "execution_mode": result["execution_mode"], "resumed_from": resumed_from,
                "inputs": canonical_json(inputs), "result": canonical_json(result),
                "tool_trace": canonical_json(result["tool_trace"]),
            }
            bound = {"id": assessment_id, "snapshot": snapshot_id, "provenance": provenance}
            rows = self.graph.execute(
                """
                MATCH (s:Snapshot {id: $snapshot, snapshot_id: $snapshot})
                CREATE (a:Assessment) SET a += $properties
                CREATE (a)-[link:USES_SNAPSHOT]->(s) SET link += $provenance
                RETURN count(a) AS created
                """,
                {**bound, "properties": properties},
            )
            if rows[0]["created"] != 1:
                raise GraphStateError("ASSESSMENT_WRITE_FAILED", "The assessment snapshot link could not be saved.")
            if targets:
                rows = self.graph.execute(
                    """
                    MATCH (a:Assessment {id: $id, snapshot_id: $snapshot})
                    UNWIND $targets AS target_id
                    MATCH (target:Application|Resource {id: target_id, snapshot_id: $snapshot})
                    CREATE (a)-[link:ASSESSES]->(target) SET link += $provenance
                    RETURN count(link) AS created
                    """,
                    {**bound, "targets": targets},
                )
                if rows[0]["created"] != len(targets):
                    raise GraphStateError("ASSESSMENT_WRITE_FAILED", "One or more assessment targets could not be linked.")
