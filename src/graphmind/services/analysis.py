"""Snapshot-pinned entity discovery, dependencies and impact assessment."""

from datetime import UTC, datetime
from time import perf_counter
from uuid import uuid4

from graphmind.graph.queries import EntityFact, GraphQueries
from graphmind.graph.relate import RelateGraph
from graphmind.graph.snapshots import SnapshotRepository
from graphmind.models.analysis import (
    AnalysisRequest, AnalysisResult, Completeness, Direction, EntityContextData, EntityType, Evidence,
    Finding, ImpactData, Limitation, Resolution, TraversalData,
)
from graphmind.services.context import entity_context, impact_context
from graphmind.services.coverage import check_coverage
from graphmind.services.rules import RULE_VERSION
from graphmind.services.traversal import traverse

ENTITY_TYPES: tuple[EntityType, ...] = ("Application", "Resource")
DEPENDENCY_AREAS = ("applications", "integrations")
IMPACT_AREAS = (*DEPENDENCY_AREAS, "owners", "processes", "process_steps", "controls", "application_controls")
RESOURCE_AREAS = ("resources", "application_resources")
CONTEXT_AREAS = (*IMPACT_AREAS, *RESOURCE_AREAS, "capabilities", "application_capabilities")
MAX_ENTITY_CANDIDATES = 100


class AnalysisError(ValueError):
    def __init__(self, code: str, message: str) -> None:
        self.code = code
        super().__init__(message)


def resolve_facts(
    graph: GraphQueries, query: str, allowed_types: tuple[EntityType, ...]
) -> tuple[Resolution, EntityFact | None]:
    query = query.strip()
    if not query:
        raise AnalysisError("INVALID_PARAMETERS", "Enter an entity ID, name, or alias.")
    matches = graph.entity_matches(query, allowed_types, MAX_ENTITY_CANDIDATES + 1)
    if not matches:
        return Resolution(
            query, graph.snapshot_id, "NEEDS_CLARIFICATION", (),
            "No entity matched. Enter a known ID, name, or alias.",
        ), None

    best_rank = matches[0][0]
    best = [fact for rank, fact in matches if rank == best_rank]
    if len(best) == 1:
        return Resolution(query, graph.snapshot_id, "RESOLVED", (best[0].entity,)), best[0]
    return Resolution(
        query, graph.snapshot_id, "NEEDS_CLARIFICATION",
        tuple(fact.entity for fact in best[:MAX_ENTITY_CANDIDATES]),
        "Multiple entities matched. Select an entity ID.", len(best) > MAX_ENTITY_CANDIDATES,
    ), None


def _findings(
    impact: ImpactData, root: EntityFact, limitations: tuple[Limitation, ...], completeness: Completeness
) -> tuple[Finding, ...]:
    results = []
    for reached in impact.traversal.applications:
        app = reached.application
        required = reached.classification == "REQUIRED"
        rule = "IMP-01" if required else "IMP-02"
        severity = app.criticality if required else ("HIGH" if app.criticality == "CRITICAL" else "MEDIUM")
        path = next(path for path in reached.paths if path.required == required)
        results.append(Finding(
            f"{rule}:{app.id}", rule, severity or "HIGH", reached.classification, (app.id,),
            f"{app.name} is reachable through a {'required' if required else 'potential'} dependency path.",
            (app.evidence_id, *path.evidence_ids), "Review the dependency path with the application owner.",
        ))
    for process in impact.processes:
        for step in process.steps:
            if step.classification == "REQUIRED":
                results.append(Finding(
                    f"IMP-03:{step.id}", "IMP-03", process.criticality, step.classification,
                    (process.id, step.id, step.application_id), f"{process.name} depends on the affected step {step.name}.",
                    (process.evidence_id, step.evidence_id), "Review continuity for this step with the process owner.",
                ))
    if limitations:
        results.append(Finding(
            f"IMP-04:{root.entity.id}", "IMP-04", "HIGH", completeness, (root.entity.id,),
            "Impact coverage or traversal is incomplete.",
            tuple(sorted({reference for issue in limitations for reference in issue.evidence_ids})),
            "Review the recorded coverage and traversal limitations before using this assessment.",
        ))
    return tuple(sorted(results, key=lambda finding: finding.finding_id))


class AnalysisService:
    def __init__(self, graph: RelateGraph) -> None:
        self._graph = graph
        self._snapshots = SnapshotRepository(graph)

    def resolve_entity(
        self, query: str, snapshot_id: str | None = None, allowed_types: tuple[EntityType, ...] = ("Application",)
    ) -> Resolution:
        snapshot = self._snapshots.select(snapshot_id)
        return resolve_facts(GraphQueries(self._graph, snapshot.snapshot_id), query, allowed_types)[0]

    def analyze(
        self, request: AnalysisRequest, *, direction: Direction = "PROVIDERS", include_inactive: bool = False
    ) -> AnalysisResult[TraversalData | EntityContextData | ImpactData]:
        started = perf_counter()
        created_at = datetime.now(UTC).isoformat().replace("+00:00", "Z")
        snapshot = self._snapshots.select(request.snapshot_id)
        graph = GraphQueries(self._graph, snapshot.snapshot_id)
        analysis_type = request.analysis_type
        allowed_types = ("Application",) if analysis_type == "DEPENDENCIES" else ENTITY_TYPES
        resolution, root = resolve_facts(graph, request.target_id, allowed_types)
        data = None
        limitations = ()
        evidence: dict[str, Evidence] = {}
        findings = ()
        truncated = resolution.truncated
        completeness: Completeness = "UNKNOWN"

        if root:
            evidence[root.evidence.evidence_id] = root.evidence
            active = root.entity.status == "ACTIVE" and root.entity.environment == "PROD"
            resource = root.entity.entity_type == "Resource"
            if analysis_type == "ENTITY_CONTEXT":
                data = entity_context(graph, root, include_inactive, evidence)
                areas = ("applications", *RESOURCE_AREAS) if resource else CONTEXT_AREAS
                coverage = check_coverage(graph, snapshot, areas, evidence)
                completeness, limitations = coverage.completeness, coverage.limitations
                if not active:
                    completeness = "UNKNOWN"
                    limitations += (Limitation("OUT_OF_COVERAGE_SCOPE", "The entity is outside the active PROD coverage scope."),)
            else:
                if not active:
                    raise AnalysisError("OUT_OF_SCOPE", f"{root.entity.id} is outside the active PROD analysis scope.")
                if direction not in ("PROVIDERS", "CONSUMERS"):
                    raise AnalysisError("INVALID_PARAMETERS", "Direction must be PROVIDERS or CONSUMERS.")
                walk = traverse(
                    graph, root, "CONSUMERS" if analysis_type == "IMPACT" else direction, request.max_depth,
                )
                data = walk.data
                evidence.update((entry.evidence_id, entry) for entry in walk.evidence)
                areas = IMPACT_AREAS if analysis_type == "IMPACT" else DEPENDENCY_AREAS
                if resource:
                    areas += RESOURCE_AREAS
                coverage = check_coverage(graph, snapshot, areas, evidence)
                completeness, limitations = coverage.completeness, coverage.limitations
                truncated = bool(walk.limitations)
                if truncated:
                    completeness = "PARTIAL"
                    limitations += walk.limitations
                if analysis_type == "IMPACT":
                    data = impact_context(graph, root, walk.data, evidence)
                    findings = _findings(data, root, limitations, completeness)

        return AnalysisResult(
            assessment_id=str(uuid4()),
            request_id=request.request_id,
            analysis_type=analysis_type,
            snapshot_id=snapshot.snapshot_id,
            as_of=snapshot.as_of,
            rule_version=RULE_VERSION,
            execution_mode="OFFLINE",
            execution_status="NEEDS_CLARIFICATION" if root is None else "COMPLETED" if completeness == "COMPLETE" else "PARTIAL",
            resolved_entities=(root.entity,) if root else (),
            resolution=resolution,
            structured_result=data,
            findings=findings,
            evidence=tuple(evidence[key] for key in sorted(evidence)),
            limitations=limitations,
            completeness=completeness,
            truncated=truncated,
            tool_trace=(),
            created_at=created_at,
            elapsed_ms=round((perf_counter() - started) * 1000, 3),
        )
