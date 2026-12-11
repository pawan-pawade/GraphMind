"""Parameterized, snapshot-scoped reads for analysis services."""

import json
from collections.abc import Iterator
from dataclasses import dataclass
from pathlib import PurePosixPath
from typing import Any

from graphmind.graph.relate import RelateGraph
from graphmind.models.analysis import Direction, Entity, EntityType, Evidence, Link


@dataclass(frozen=True)
class EntityFact:
    entity: Entity
    evidence: Evidence


@dataclass(frozen=True)
class Neighbor:
    application: EntityFact
    link: Link
    evidence: Evidence


@dataclass(frozen=True)
class Assignment:
    application_id: str
    record: Evidence
    link: Evidence


@dataclass(frozen=True)
class ProcessStepUse:
    application_id: str
    step: Evidence
    process: Evidence
    owner: Evidence | None


@dataclass(frozen=True)
class CoverageFact:
    area: str
    status: str
    as_of: str
    scope: str
    evidence: Evidence


ENTITY_QUERY = """
MATCH (n:Application|Resource {snapshot_id: $snapshot})
WHERE labels(n)[0] IN $types
WITH n, CASE
    WHEN n.id = $query THEN 0
    WHEN toLower(trim(n.name)) = $normalized
         OR any(alias IN coalesce(n.aliases, []) WHERE toLower(trim(alias)) = $normalized) THEN 1
    WHEN toLower(trim(n.name)) CONTAINS $normalized
         OR any(alias IN coalesce(n.aliases, []) WHERE toLower(trim(alias)) CONTAINS $normalized) THEN 2
    ELSE 3 END AS rank
WHERE rank < 3
RETURN properties(n) AS entity, labels(n)[0] AS kind, rank
ORDER BY rank, n.id LIMIT $limit
"""

_ACTIVE_APP = "{snapshot_id: $snapshot, status: 'ACTIVE', environment: 'PROD'}"
_ACTIVE_LINK = "{snapshot_id: $snapshot, status: 'ACTIVE'}"
_NEIGHBOR_PATTERNS = {
    "PROVIDERS": f"(origin:Application {_ACTIVE_APP})-[link:DEPENDS_ON {_ACTIVE_LINK}]->(peer:Application {_ACTIVE_APP})",
    "CONSUMERS": f"(origin:Application {_ACTIVE_APP})<-[link:DEPENDS_ON {_ACTIVE_LINK}]-(peer:Application {_ACTIVE_APP})",
    "RESOURCE": f"(origin:Resource {_ACTIVE_APP})<-[link:RUNS_ON {_ACTIVE_LINK}]-(peer:Application {_ACTIVE_APP})",
}
NEIGHBOR_QUERIES = {
    key: f"""
    MATCH {pattern}
    WHERE origin.id IN $frontier AND NOT peer.id IN $exclude
      AND (NOT $required_only OR link.required = true)
    RETURN origin.id AS start_id, properties(peer) AS application,
           type(link) AS relationship, properties(link) AS link
    ORDER BY start_id, link.id, peer.id LIMIT $limit
    """
    for key, pattern in _NEIGHBOR_PATTERNS.items()
}

_APP_ASSIGNMENTS = {
    "owners": "[link:OWNED_BY {snapshot_id: $snapshot}]->(related:Owner {snapshot_id: $snapshot})",
    "capabilities": f"[link:SUPPORTS {_ACTIVE_LINK}]->(related:Capability {{snapshot_id: $snapshot}})",
    "primary_capabilities": "[link:SUPPORTS {snapshot_id: $snapshot, status: 'ACTIVE', role: 'PRIMARY'}]"
                            "->(related:Capability {snapshot_id: $snapshot})",
    "controls": f"[link:IMPLEMENTS {_ACTIVE_LINK}]->(related:Control {{snapshot_id: $snapshot}})",
    "resources": f"[link:RUNS_ON {_ACTIVE_LINK}]->(related:Resource {_ACTIVE_LINK})",
}
APP_ASSIGNMENT_QUERIES = {
    kind: f"""
    MATCH (app:Application {{snapshot_id: $snapshot}})-{pattern}
    WHERE app.id IN $applications
    RETURN app.id AS application_id, properties(related) AS record, properties(link) AS link
    ORDER BY app.id, related.id, link.id SKIP $offset LIMIT $limit
    """
    for kind, pattern in _APP_ASSIGNMENTS.items()
}
PROCESS_STEPS = """
MATCH (process:BusinessProcess {snapshot_id: $snapshot, status: 'ACTIVE'})
      -[:HAS_STEP {snapshot_id: $snapshot}]->(step:ProcessStep {snapshot_id: $snapshot, status: 'ACTIVE'})
      -[:USES_APPLICATION {snapshot_id: $snapshot, status: 'ACTIVE'}]->(app:Application {snapshot_id: $snapshot})
WHERE app.id IN $applications
OPTIONAL MATCH (process)-[:OWNED_BY {snapshot_id: $snapshot}]->(owner:Owner {snapshot_id: $snapshot})
RETURN app.id AS application_id, properties(step) AS step,
       properties(process) AS process, properties(owner) AS owner
ORDER BY process.id, step.sequence, step.id SKIP $offset LIMIT $limit
"""
INTEGRATIONS = """
MATCH (app:Application {id: $id, snapshot_id: $snapshot})
      -[link:DEPENDS_ON {snapshot_id: $snapshot}]-(peer:Application {snapshot_id: $snapshot})
MATCH (i:Integration {id: link.integration_id, snapshot_id: $snapshot})
WHERE $history OR (link.status = 'ACTIVE' AND app.status = 'ACTIVE' AND peer.status = 'ACTIVE'
                   AND app.environment = 'PROD' AND peer.environment = 'PROD')
RETURN properties(i) AS integration, peer.id AS peer_id,
       CASE WHEN i.consumer_id = app.id THEN 'PROVIDERS' ELSE 'CONSUMERS' END AS direction
ORDER BY i.id SKIP $offset LIMIT $limit
"""
RESOURCE_DEPENDENTS = f"""
MATCH (app:Application {_ACTIVE_APP})-[link:RUNS_ON {_ACTIVE_LINK}]->
      (resource:Resource {{id: $id, snapshot_id: $snapshot}})
RETURN app.id AS application_id, properties(app) AS record, properties(link) AS link
ORDER BY app.id, link.id SKIP $offset LIMIT $limit
"""
COVERAGE = """
MATCH (:Snapshot {id: $snapshot, snapshot_id: $snapshot})-[:HAS_COVERAGE {snapshot_id: $snapshot}]->
      (coverage:Coverage {snapshot_id: $snapshot})
WHERE coverage.area IN $areas
RETURN properties(coverage) AS coverage
ORDER BY coverage.area SKIP $offset LIMIT $limit
"""
ACTIVE_APPLICATIONS = f"""
MATCH (app:Application {_ACTIVE_APP})
RETURN properties(app) AS application
ORDER BY app.id SKIP $offset LIMIT $limit
"""
ENTITY_CATALOG = """
MATCH (n:Application|Resource {snapshot_id: $snapshot})
RETURN properties(n) AS entity, labels(n)[0] AS kind
ORDER BY n.id SKIP $offset LIMIT $limit
"""
PORTFOLIO = """
MATCH (app:Application {snapshot_id: $snapshot, status: 'ACTIVE'})
RETURN count(app) AS active_applications,
       count(CASE WHEN app.lifecycle = 'LEGACY' THEN 1 END) AS legacy_applications,
       coalesce(sum(app.annual_run_cost_usd), 0) AS annual_cost_usd,
       count(app) - count(app.annual_run_cost_usd) AS unknown_costs
"""
MIGRATION_OPTIONS = f"""
MATCH (source:Application {_ACTIVE_APP})<-[:REPLACES_SOURCE {{snapshot_id: $snapshot}}]-
      (option:MigrationOption {{snapshot_id: $snapshot}})-[:PROPOSES_TARGET {{snapshot_id: $snapshot}}]->
      (target:Application {_ACTIVE_APP})
WHERE source.id IN $sources AND target.id IN $targets
RETURN source.id AS source_id, target.id AS target_id, properties(option) AS option
ORDER BY source.id, target.id, option.id SKIP $offset LIMIT $limit
"""
INTEGRATION_OWNERS = """
MATCH (i:Integration {snapshot_id: $snapshot})-[:OWNED_BY {snapshot_id: $snapshot}]->
      (owner:Owner {snapshot_id: $snapshot})
WHERE i.id IN $ids
RETURN i.id AS id, properties(owner) AS owner
ORDER BY i.id SKIP $offset LIMIT $limit
"""
EVIDENCE_NODES = """
MATCH (record {snapshot_id: $snapshot})
WHERE record.evidence_id IN $ids
RETURN properties(record) AS record
ORDER BY record.evidence_id SKIP $offset LIMIT $limit
"""
EVIDENCE_RELATIONSHIPS = """
MATCH (source {snapshot_id: $snapshot})-[link {snapshot_id: $snapshot}]->(target {snapshot_id: $snapshot})
WHERE link.evidence_id IN $ids
RETURN properties(link) AS record, source.id AS source_id, target.id AS target_id, type(link) AS relationship
ORDER BY link.evidence_id, relationship, source_id, target_id SKIP $offset LIMIT $limit
"""


def _evidence(properties: dict[str, Any]) -> Evidence:
    file = properties["source_file"]
    return Evidence(
        evidence_id=properties["evidence_id"],
        snapshot_id=properties["snapshot_id"],
        record_type=PurePosixPath(file).stem,
        source_file=file,
        source_record_id=properties["source_record_id"],
        source_system=properties["source_system"],
        observed_at=properties["observed_at"],
        synthetic=properties["source_kind"] == "SYNTHETIC",
        source_record=json.loads(properties["record_json"]),
    )


def _entity(properties: dict[str, Any], kind: EntityType) -> EntityFact:
    evidence = _evidence(properties)
    return EntityFact(
        Entity(
            properties["id"], properties["name"], kind, properties["status"],
            properties["environment"], properties.get("criticality"), evidence.evidence_id,
        ),
        evidence,
    )


def _assignment(row: dict[str, Any]) -> Assignment:
    return Assignment(row["application_id"], _evidence(row["record"]), _evidence(row["link"]))


class GraphQueries:
    def __init__(self, graph: RelateGraph, snapshot_id: str) -> None:
        self._graph = graph
        self.snapshot_id = snapshot_id

    def _read(self, statement: str, **parameters: Any) -> list[dict[str, Any]]:
        return self._graph.execute(statement, {"snapshot": self.snapshot_id, **parameters})

    def _pages(self, query: str, **parameters: Any) -> Iterator[dict[str, Any]]:
        page_size = 250
        offset = 0
        while True:
            rows = self._read(query, offset=offset, limit=page_size, **parameters)
            yield from rows
            if len(rows) < page_size:
                return
            offset += len(rows)

    def entity_matches(
        self, query: str, allowed_types: tuple[EntityType, ...], limit: int
    ) -> list[tuple[int, EntityFact]]:
        rows = self._read(ENTITY_QUERY, query=query, normalized=query.lower(), types=list(allowed_types), limit=limit)
        return [(row["rank"], _entity(row["entity"], row["kind"])) for row in rows]

    def neighbors(
        self,
        frontier: list[str],
        direction: Direction,
        limit: int,
        *,
        resource_root: bool = False,
        exclude: tuple[str, ...] = (),
        required_only: bool = False,
    ) -> list[Neighbor]:
        query = NEIGHBOR_QUERIES["RESOURCE" if resource_root else direction]
        rows = self._read(query, frontier=frontier, limit=limit, exclude=list(exclude), required_only=required_only)
        neighbors = []
        for row in rows:
            app = _entity(row["application"], "Application")
            values = row["link"]
            evidence = _evidence(values)
            link = Link(
                row["start_id"], app.entity.id, values["id"], row["relationship"],
                values.get("integration_type"), values["status"], values["required"], evidence.evidence_id,
            )
            neighbors.append(Neighbor(app, link, evidence))
        return neighbors

    def application_assignments(self, kind: str, application_ids: list[str]) -> tuple[Assignment, ...]:
        return tuple(
            _assignment(row) for row in self._pages(APP_ASSIGNMENT_QUERIES[kind], applications=application_ids)
        )

    def process_steps(self, application_ids: list[str]) -> tuple[ProcessStepUse, ...]:
        return tuple(
            ProcessStepUse(
                row["application_id"], _evidence(row["step"]), _evidence(row["process"]),
                _evidence(row["owner"]) if row["owner"] else None,
            )
            for row in self._pages(PROCESS_STEPS, applications=application_ids)
        )

    def integrations(self, application_id: str, include_inactive: bool) -> tuple[tuple[Evidence, str, Direction], ...]:
        return tuple(
            (_evidence(row["integration"]), row["peer_id"], row["direction"])
            for row in self._pages(INTEGRATIONS, id=application_id, history=include_inactive)
        )

    def resource_dependents(self, resource_id: str) -> tuple[Assignment, ...]:
        return tuple(_assignment(row) for row in self._pages(RESOURCE_DEPENDENTS, id=resource_id))

    def coverage(self, areas: tuple[str, ...]) -> tuple[CoverageFact, ...]:
        facts = []
        for row in self._pages(COVERAGE, areas=list(areas)):
            values = row["coverage"]
            facts.append(CoverageFact(values["area"], values["status"], values["as_of"], values["scope"], _evidence(values)))
        return tuple(facts)

    def active_applications(self) -> tuple[EntityFact, ...]:
        return tuple(_entity(row["application"], "Application") for row in self._pages(ACTIVE_APPLICATIONS))

    def entity_catalog(self) -> tuple[EntityFact, ...]:
        return tuple(_entity(row["entity"], row["kind"]) for row in self._pages(ENTITY_CATALOG))

    def portfolio(self) -> dict[str, int]:
        stats = self._read(PORTFOLIO)[0]
        stats.update(self._read("MATCH (c:Capability {snapshot_id: $snapshot}) RETURN count(c) AS capabilities")[0])
        return stats

    def migration_options(self, sources: list[str], targets: list[str]) -> dict[tuple[str, str], Evidence]:
        return {
            (row["source_id"], row["target_id"]): _evidence(row["option"])
            for row in self._pages(MIGRATION_OPTIONS, sources=sources, targets=targets)
        }

    def integration_owners(self, integration_ids: list[str]) -> dict[str, Evidence]:
        return {
            row["id"]: _evidence(row["owner"])
            for row in self._pages(INTEGRATION_OWNERS, ids=integration_ids)
        }

    def evidence_for(self, ids: list[str]) -> tuple[tuple[Evidence, ...], list[dict[str, str]]]:
        records = {}
        for row in self._pages(EVIDENCE_NODES, ids=ids):
            fact = _evidence(row["record"])
            records[fact.evidence_id] = fact
        relationships = []
        for row in self._pages(EVIDENCE_RELATIONSHIPS, ids=ids):
            fact = _evidence(row["record"])
            records.setdefault(fact.evidence_id, fact)
            relationships.append({"evidence_id": fact.evidence_id, "source_id": row["source_id"],
                                  "target_id": row["target_id"], "relationship": row["relationship"]})
        return tuple(records[key] for key in sorted(records)), relationships
