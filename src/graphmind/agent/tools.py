"""The allowlisted graph tools and their typed dispatch."""

import json
from dataclasses import dataclass, replace
from time import perf_counter

import relate

from graphmind.agent.planner import references
from graphmind.graph.queries import GraphQueries
from graphmind.graph.relate import RelateGraph
from graphmind.graph.snapshots import GraphStateError, SnapshotInfo
from graphmind.models.agent import (
    AgentStatus, CandidateArgs, ConsolidationArgs, ContextArgs, DependencyArgs, EvidenceArgs, ImpactArgs,
    PairArgs, ResolveArgs, RetirementArgs, ToolCall, ToolError, ToolResponse, ToolTrace,
)
from graphmind.models.analysis import AnalysisRequest, AnalysisResult, Entity, Evidence, Finding, ImpactData, Resolution, TraversalData
from graphmind.models.decisions import CandidatesRequest, ConsolidationRequest, RetirementRequest
from graphmind.models.serialization import canonical_json
from graphmind.services.analysis import AnalysisError, AnalysisService, resolve_facts
from graphmind.services.coverage import check_coverage
from graphmind.services.decision_math import compare_capabilities
from graphmind.services.decision_rules import CAPABILITY_AREAS, CONTROL_AREAS, capability_index, consolidation_controls
from graphmind.services.decisions import DecisionService


@dataclass(frozen=True)
class ToolExecution:
    response: ToolResponse
    status: AgentStatus = "COMPLETED"
    row_count: int = 0
    evidence: tuple[Evidence, ...] = ()
    findings: tuple[Finding, ...] = ()
    resolution: Resolution | None = None


def _wire(data: object) -> dict:
    return json.loads(canonical_json(data))


def _analysis_execution(result: AnalysisResult) -> ToolExecution:
    data = result.structured_result
    rows = int(data is not None)
    if isinstance(data, ImpactData):
        rows = len(data.traversal.applications)
    elif isinstance(data, TraversalData):
        rows = len(data.applications)
    elif result.analysis_type == "CANDIDATES" and data is not None:
        rows = len(data.candidates)
    evidence_ids = [item.evidence_id for item in result.evidence]
    return ToolExecution(
        ToolResponse(data=_wire(data) if data is not None else None, evidence_ids=evidence_ids,
                     warnings=list(result.limitations), completeness=result.completeness, truncated=result.truncated),
        result.execution_status, rows, result.evidence, result.findings, result.resolution,
    )


class ToolRegistry:
    def __init__(self, graph: RelateGraph, snapshot: SnapshotInfo, request_id: str) -> None:
        self.graph = GraphQueries(graph, snapshot.snapshot_id)
        self.snapshot = snapshot
        self.request_id = request_id
        self.analysis = AnalysisService(graph)
        self.decisions = DecisionService(graph)
        self._cache: dict[tuple[str, str], ToolExecution] = {}

    def execute(self, call: ToolCall, bindings: dict[str, Entity]) -> tuple[ToolTrace, ToolExecution]:
        started = perf_counter()
        parameters = call.arguments.model_dump(exclude_none=True)
        parameters["snapshot_id"] = self.snapshot.snapshot_id
        try:
            if call.arguments.snapshot_id not in (None, self.snapshot.snapshot_id):
                raise AnalysisError("SNAPSHOT_MISMATCH", "Tool arguments must use the pinned snapshot.")
            resolved = {}
            for field, reference in references(call).items():
                if reference not in bindings:
                    raise AnalysisError("UNRESOLVED_ENTITY", "A prerequisite entity could not be resolved.")
                entity = bindings[reference]
                if field not in {"root_id", "entity_id"} and entity.entity_type != "Application":
                    raise AnalysisError("INVALID_ENTITY_TYPE", "This tool requires an application.")
                if field != "entity_id" and (entity.status != "ACTIVE" or entity.environment != "PROD"):
                    raise AnalysisError("OUT_OF_SCOPE", "This tool requires an active PROD entity.")
                parameters[field] = entity.id
                resolved[field] = entity
            key = (call.tool, canonical_json(parameters))
            execution = self._cache.get(key)
            if execution is None:
                execution = self._dispatch(call, parameters, resolved)
                self._cache[key] = execution
        except (AnalysisError, GraphStateError) as error:
            execution = ToolExecution(ToolResponse(error=ToolError(code=error.code, message=str(error))), "ERROR")
        except relate.Error as error:
            timeout = error.neo4j_code == "Neo.ClientError.Transaction.TransactionTimedOutClientConfiguration"
            execution = ToolExecution(ToolResponse(error=ToolError(
                code="TIMEOUT" if timeout else "GRAPH_UNAVAILABLE",
                message="The graph query timed out." if timeout else "The graph could not complete the tool query.",
                retryable=bool(error.retryable),
            )), "ERROR")
        elapsed = round((perf_counter() - started) * 1000, 3)
        execution = replace(execution, response=execution.response.model_copy(update={"elapsed_ms": elapsed}))
        return ToolTrace(
            step_id=call.id, tool=call.tool, parameters=parameters, status=execution.status,
            row_count=execution.row_count, elapsed_ms=elapsed, response=execution.response,
        ), execution

    def _dispatch(self, call: ToolCall, parameters: dict, resolved: dict[str, Entity]) -> ToolExecution:
        args = call.arguments
        common = {"request_id": self.request_id, "snapshot_id": self.snapshot.snapshot_id}
        if isinstance(args, ResolveArgs):
            resolution, fact = resolve_facts(self.graph, args.query, tuple(args.allowed_types))
            records = (fact.evidence,) if fact else ()
            return ToolExecution(
                ToolResponse(data=_wire(resolution), evidence_ids=[item.evidence_id for item in records],
                             completeness="COMPLETE" if fact else "UNKNOWN", truncated=resolution.truncated),
                "COMPLETED" if fact else "NEEDS_CLARIFICATION", len(resolution.candidates), records, resolution=resolution,
            )
        if isinstance(args, ContextArgs):
            return _analysis_execution(self.analysis.analyze(AnalysisRequest(
                analysis_type="ENTITY_CONTEXT", target_id=parameters["entity_id"], **common,
            )))
        if isinstance(args, DependencyArgs):
            return _analysis_execution(self.analysis.analyze(AnalysisRequest(
                analysis_type="DEPENDENCIES", target_id=parameters["application_id"], max_depth=args.max_depth, **common,
            ), direction=args.direction))
        if isinstance(args, ImpactArgs):
            return _analysis_execution(self.analysis.analyze(AnalysisRequest(
                analysis_type="IMPACT", target_id=parameters["root_id"], max_depth=args.max_depth, **common,
            )))
        if isinstance(args, CandidateArgs):
            return _analysis_execution(self.decisions.discover_candidates(CandidatesRequest(
                source_id=parameters.get("source_id"), **common,
            )))
        if isinstance(args, ConsolidationArgs):
            return _analysis_execution(self.decisions.assess_consolidation(ConsolidationRequest(
                source_id=parameters["source_id"], target_id=parameters["target_id"], max_depth=args.max_depth, **common,
            )))
        if isinstance(args, RetirementArgs):
            return _analysis_execution(self.decisions.assess_retirement(RetirementRequest(
                application_id=parameters["application_id"], max_depth=args.max_depth, **common,
            )))
        if isinstance(args, PairArgs):
            return self._compare(call.tool, resolved["source_id"], resolved["target_id"])
        if isinstance(args, EvidenceArgs):
            ids = sorted(set(args.evidence_ids))
            if any(not item.startswith(f"{self.snapshot.snapshot_id}:") for item in ids):
                raise AnalysisError("SNAPSHOT_MISMATCH", "Evidence must belong to the pinned snapshot.")
            records, relationships = self.graph.evidence_for(ids)
            if {record.evidence_id for record in records} != set(ids):
                raise AnalysisError("EVIDENCE_NOT_FOUND", "One or more evidence references were not found.")
            data = _wire({"records": records, "relationships": relationships})
            return ToolExecution(ToolResponse(data=data, evidence_ids=ids, completeness="COMPLETE"),
                                 row_count=len(records), evidence=records)
        raise AnalysisError("TOOL_NOT_ALLOWED", "This tool is outside the read-only catalog.")

    def _compare(self, tool: str, source: Entity, target: Entity) -> ToolExecution:
        kind = "primary_capabilities" if tool == "compare_capabilities" else "controls"
        areas = CAPABILITY_AREAS if kind == "primary_capabilities" else CONTROL_AREAS
        assignments = self.graph.application_assignments(kind, [source.id, target.id])
        records = {item.evidence_id: item for row in assignments for item in (row.record, row.link)}
        coverage = check_coverage(self.graph, self.snapshot, areas, records)
        findings: list[Finding] = []
        if kind == "primary_capabilities":
            index = capability_index(assignments)
            source_mappings = index.get(source.id, {})
            comparison = compare_capabilities(source_mappings, index.get(target.id, {}))
            gaps = tuple(
                key for key in comparison.missing_primary_ids if source_mappings[key].record.source_record["mandatory"]
            ) if coverage.covers(areas) else ()
            data = _wire({"comparison": comparison, "mandatory_capability_gaps": gaps})
            count = len(set(comparison.source_primary_ids) | set(comparison.target_primary_ids))
        else:
            controls = consolidation_controls(source.id, target.id, assignments, coverage, findings)
            data = _wire({"scoped_controls": controls})
            count = len(controls)
        incomplete = coverage.completeness != "COMPLETE" or any(item.status == "UNKNOWN" for item in findings)
        completeness = "PARTIAL" if incomplete and coverage.completeness == "COMPLETE" else coverage.completeness
        return ToolExecution(
            ToolResponse(data=data, evidence_ids=sorted(records), completeness=completeness, warnings=list(coverage.limitations)),
            "PARTIAL" if incomplete else "COMPLETED", count, tuple(records.values()), tuple(findings),
        )
