"""Read-only consolidation and retirement assessments on a pinned snapshot."""

from dataclasses import dataclass, field
from datetime import UTC, datetime
from fractions import Fraction
from time import perf_counter
from uuid import uuid4

from graphmind.graph.queries import Assignment, EntityFact, GraphQueries
from graphmind.graph.relate import RelateGraph
from graphmind.graph.snapshots import SnapshotInfo, SnapshotRepository
from graphmind.models.analysis import (
    AnalysisResult, DecisionAnalysisType, Entity, Evidence, EvidenceCheck, Finding, Limitation, Resolution,
)
from graphmind.models.decisions import (
    Candidate, CandidateDiscovery, CandidatesRequest, ConsolidationData, ConsolidationRequest,
    DecisionRequest, FinancialEstimate, RetirementData, RetirementRequest,
)
from graphmind.services.analysis import AnalysisError, IMPACT_AREAS, RESOURCE_AREAS, resolve_facts
from graphmind.services.coverage import CoverageReport, check_coverage
from graphmind.services.decision_math import compare_capabilities, decimal_ratio, financial_estimate
from graphmind.services.decision_rules import (
    CAPABILITY_AREAS, capability_index, consolidation_capabilities, consolidation_controls,
    retirement_capabilities, retirement_controls,
)
from graphmind.services.migration import MigrationInputs, migration_inputs, migration_plan
from graphmind.services.rules import (
    CANDIDATE_THRESHOLD, RULE_VERSION, consolidation_decision, finding, order_findings, retirement_decision,
)

CONSOLIDATION_AREAS = (*IMPACT_AREAS, "capabilities", "application_capabilities", "migration_options", *RESOURCE_AREAS)
RETIREMENT_AREAS = (*IMPACT_AREAS, "capabilities", "application_capabilities", *RESOURCE_AREAS)
DecisionData = CandidateDiscovery | ConsolidationData | RetirementData


@dataclass
class _Assessment:
    graph: GraphQueries
    snapshot: SnapshotInfo
    request: DecisionRequest
    kind: DecisionAnalysisType
    started: float
    created_at: str
    evidence: dict[str, Evidence] = field(default_factory=dict)
    resolved: list[Entity] = field(default_factory=list)
    resolution: Resolution | None = None

    def remember(self, *records: Evidence) -> None:
        self.evidence.update((record.evidence_id, record) for record in records)

    def assignments(self, kind: str, application_ids: list[str]) -> tuple[Assignment, ...]:
        assignments = self.graph.application_assignments(kind, application_ids)
        for item in assignments:
            self.remember(item.record, item.link)
        return assignments

    def application(self, query: str, lifecycle: str | None = None) -> EntityFact | None:
        resolution, fact = resolve_facts(self.graph, query, ("Application",))
        if fact is None:
            self.resolution = resolution
            return None
        if fact.entity.status != "ACTIVE" or fact.entity.environment != "PROD":
            raise AnalysisError("OUT_OF_SCOPE", f"{fact.entity.id} is outside the active PROD analysis scope.")
        if lifecycle and fact.evidence.source_record["lifecycle"] != lifecycle:
            raise AnalysisError("INELIGIBLE_LIFECYCLE", f"{fact.entity.id} must have lifecycle {lifecycle} for this role.")
        self.remember(fact.evidence)
        self.resolved.append(fact.entity)
        return fact

    def report(
        self,
        data: DecisionData | None = None,
        *,
        findings: list[Finding] | None = None,
        coverage: CoverageReport | None = None,
        limitations: tuple[Limitation, ...] = (),
        truncated: bool = False,
    ) -> AnalysisResult[DecisionData]:
        ordered = order_findings(findings or [])
        completeness = coverage.completeness if coverage else "UNKNOWN"
        if truncated or (completeness == "COMPLETE" and any(item.status == "UNKNOWN" for item in ordered)):
            completeness = "PARTIAL"
        status = "NEEDS_CLARIFICATION" if self.resolution else "COMPLETED" if completeness == "COMPLETE" else "PARTIAL"
        return AnalysisResult(
            str(uuid4()), self.request.request_id, self.kind, self.snapshot.snapshot_id, self.snapshot.as_of,
            RULE_VERSION, "OFFLINE", status, tuple(self.resolved), self.resolution, data, ordered,
            tuple(self.evidence[key] for key in sorted(self.evidence)), limitations, completeness, truncated,
            (), self.created_at, round((perf_counter() - self.started) * 1000, 3),
        )


class DecisionService:
    def __init__(self, graph: RelateGraph) -> None:
        self._graph = graph
        self._snapshots = SnapshotRepository(graph)

    def _start(self, request: DecisionRequest, kind: DecisionAnalysisType) -> _Assessment:
        started = perf_counter()
        snapshot = self._snapshots.select(request.snapshot_id)
        return _Assessment(
            GraphQueries(self._graph, snapshot.snapshot_id), snapshot, request, kind, started,
            datetime.now(UTC).isoformat().replace("+00:00", "Z"),
        )

    def discover_candidates(self, request: CandidatesRequest) -> AnalysisResult[DecisionData]:
        case = self._start(request, "CANDIDATES")
        source = case.application(request.source_id, "LEGACY") if request.source_id else None
        if case.resolution:
            return case.report()

        applications = case.graph.active_applications()
        sources = (source,) if source else tuple(
            fact for fact in applications if fact.evidence.source_record["lifecycle"] == "LEGACY"
        )
        targets = tuple(fact for fact in applications if fact.evidence.source_record["lifecycle"] == "STRATEGIC")
        case.remember(*(fact.evidence for fact in (*sources, *targets)))
        source_ids = [fact.entity.id for fact in sources]
        target_ids = [fact.entity.id for fact in targets]
        capabilities = capability_index(case.assignments("primary_capabilities", source_ids + target_ids))
        options = case.graph.migration_options(source_ids, target_ids)
        coverage = check_coverage(case.graph, case.snapshot, CAPABILITY_AREAS, case.evidence)

        ranked = []
        unscored = []
        for legacy in sources:
            source_id = legacy.entity.id
            primary = capabilities.get(source_id, {})
            if not primary:
                unscored.append(source_id)
                continue
            for strategic in targets:
                target_id = strategic.entity.id
                comparison = compare_capabilities(primary, capabilities.get(target_id, {}))
                overlap = Fraction(comparison.shared_weight, comparison.union_weight)
                if overlap < CANDIDATE_THRESHOLD:
                    continue
                directional = Fraction(comparison.shared_weight, comparison.source_weight)
                option = options.get((source_id, target_id))
                refs = (legacy.evidence.evidence_id, strategic.evidence.evidence_id, *comparison.evidence_ids)
                if option:
                    case.remember(option)
                    refs += (option.evidence_id,)
                mandatory_gaps = ()
                if coverage.covers(CAPABILITY_AREAS):
                    mandatory_gaps = tuple(
                        capability_id for capability_id in comparison.missing_primary_ids
                        if primary[capability_id].record.source_record["mandatory"]
                    )
                assert comparison.overlap_percent is not None and comparison.coverage_percent is not None
                candidate = Candidate(
                    source_id, target_id, legacy.entity.name, strategic.entity.name,
                    decimal_ratio(overlap), decimal_ratio(directional),
                    comparison.overlap_percent, comparison.coverage_percent, comparison.missing_primary_ids, mandatory_gaps,
                    option.source_record["technical_fit"] if option else None, tuple(sorted(set(refs))),
                )
                ranked.append((-overlap, -directional, source_id, target_id, candidate))

        return case.report(
            CandidateDiscovery(
                tuple(row[-1] for row in sorted(ranked, key=lambda row: row[:4])),
                decimal_ratio(CANDIDATE_THRESHOLD), tuple(sorted(unscored)),
            ),
            coverage=coverage, limitations=coverage.limitations,
        )

    def assess_consolidation(self, request: ConsolidationRequest) -> AnalysisResult[DecisionData]:
        case = self._start(request, "CONSOLIDATION")
        source = case.application(request.source_id)
        if source is None:
            return case.report()
        target = case.application(request.target_id)
        if target is None:
            return case.report()
        pair = (source.entity.id, target.entity.id)
        if pair[0] == pair[1]:
            raise AnalysisError("SAME_APPLICATION", "Source and target must be distinct applications.")
        if source.evidence.source_record["lifecycle"] != "LEGACY" or target.evidence.source_record["lifecycle"] != "STRATEGIC":
            raise AnalysisError("INELIGIBLE_LIFECYCLE", "Consolidation requires a LEGACY source and a STRATEGIC target.")

        findings: list[Finding] = []
        base = (source.evidence.evidence_id, target.evidence.evidence_id)
        coverage = check_coverage(case.graph, case.snapshot, CONSOLIDATION_AREAS, case.evidence)
        capabilities = capability_index(case.assignments("primary_capabilities", list(pair)))
        primary = capabilities.get(pair[0], {})
        comparison = compare_capabilities(primary, capabilities.get(pair[1], {}))
        gaps = consolidation_capabilities(*pair, primary, comparison, base, coverage, findings)
        controls = consolidation_controls(*pair, case.assignments("controls", list(pair)), coverage, findings)

        option = case.graph.migration_options([pair[0]], [pair[1]]).get(pair)
        if option:
            case.remember(option)
        financial = financial_estimate(source.evidence, option)
        _feasibility(pair, base, option, financial, coverage, findings)

        inputs = migration_inputs(case.graph, source, target, request.max_depth, case.evidence)
        limits = (*coverage.limitations, *inputs.traversal_limitations, *inputs.owner_limitations)
        _unknown_findings("CON-09", pair, base, limits, findings)
        _obligation_findings(inputs, pair, findings, consolidation=True)
        review_ids = (*comparison.evidence_ids, *(ref for item in controls for ref in item.evidence_ids))
        option_data = option.source_record if option else {}

        data = ConsolidationData(
            *pair, consolidation_decision(findings), comparison, gaps,
            tuple(item.control for item in controls if item.outcome == "GAP"), controls,
            option.source_record_id if option else None, option_data.get("technical_fit"),
            option_data.get("data_disposition"), option_data.get("approval_status"),
            _ids(inputs.required_integrations), _ids(inputs.optional_integrations),
            _ids(tuple(use.step for use in inputs.required_steps)), _ids(tuple(use.step for use in inputs.optional_steps)),
            financial, inputs.impact, inputs.resources, migration_plan(source, target, inputs, review_ids, option),
        )
        return case.report(data, findings=findings, coverage=coverage, limitations=limits, truncated=bool(inputs.traversal_limitations))

    def assess_retirement(self, request: RetirementRequest) -> AnalysisResult[DecisionData]:
        case = self._start(request, "RETIREMENT")
        source = case.application(request.application_id)
        if source is None:
            return case.report()

        source_id = source.entity.id
        entities = (source_id,)
        base = (source.evidence.evidence_id,)
        findings: list[Finding] = []
        coverage = check_coverage(case.graph, case.snapshot, RETIREMENT_AREAS, case.evidence)
        inputs = migration_inputs(case.graph, source, None, request.max_depth, case.evidence)
        limits = (*coverage.limitations, *inputs.traversal_limitations, *inputs.owner_limitations)
        _unknown_findings("RET-05", entities, base, limits, findings)
        _obligation_findings(inputs, entities, findings, consolidation=False)

        active_ids = [fact.entity.id for fact in case.graph.active_applications()]
        capabilities = capability_index(case.assignments("primary_capabilities", active_ids))
        controls = case.assignments("controls", active_ids)
        unique = retirement_capabilities(source_id, capabilities, coverage, findings)
        sole = retirement_controls(source_id, controls, coverage, findings)
        for resource in inputs.resources:
            resource_id = resource.record["id"]
            findings.append(finding(
                "RET-06", resource_id, (*entities, resource_id), resource.evidence_ids,
                disposition="INVENTORY", severity="INFO", message=f"Inventory the current resource dependency on {resource_id}.",
            ))

        review_ids = tuple(
            ref for item in findings if item.rule_id in {"RET-03", "RET-04"} for ref in item.evidence_ids
        )
        data = RetirementData(
            source_id, retirement_decision(findings), _ids(inputs.required_integrations), _ids(inputs.optional_integrations),
            _ids(tuple(use.step for use in inputs.required_steps)), _ids(tuple(use.step for use in inputs.optional_steps)),
            unique, sole, inputs.resources, inputs.impact, migration_plan(source, None, inputs, review_ids, None),
        )
        return case.report(data, findings=findings, coverage=coverage, limitations=limits, truncated=bool(inputs.traversal_limitations))


def _ids(records: tuple[Evidence, ...]) -> tuple[str, ...]:
    return tuple(record.source_record_id for record in records)


def _unknown_findings(
    rule: str, entities: tuple[str, ...], base: tuple[str, ...], limits: tuple[Limitation, ...], findings: list[Finding]
) -> None:
    for index, issue in enumerate(limits):
        findings.append(finding(
            rule, f"{issue.code}:{index}", entities, (*base, *issue.evidence_ids), message=issue.message,
        ))


def _feasibility(
    pair: tuple[str, str], base: tuple[str, ...], option: Evidence | None,
    financial: FinancialEstimate, coverage: CoverageReport, findings: list[Finding],
) -> None:
    if option is None:
        check = EvidenceCheck(
            "PROPOSES_TARGET", pair[1], {"source_relationship": "REPLACES_SOURCE", "source_id": pair[0]},
            0, coverage.references(("migration_options",)),
        )
        findings.append(finding(
            "CON-05", "option", pair, base, message="No directional migration option was found.", checks=(check,),
        ))
    else:
        data = option.source_record
        refs = (option.evidence_id,)
        if data["technical_fit"] == "FAIL":
            findings.append(finding("CON-04", "fit", pair, refs))
        elif data["technical_fit"] == "UNKNOWN":
            findings.append(finding("CON-05", "fit", pair, refs, message="Technical fit is unknown."))
        if data["data_disposition"] == "UNKNOWN":
            findings.append(finding("CON-05", "disposition", pair, refs, message="Data disposition is unknown."))
        elif data["data_disposition"] == "PLANNED":
            findings.append(finding("CON-07", "disposition", pair, refs))

    if None in (financial.gross_avoided_annual_cost_usd, financial.target_incremental_annual_cost_usd, financial.one_time_migration_cost_usd):
        findings.append(finding(
            "CON-09", "costs", pair, financial.evidence_ids, message="One or more required financial inputs are unknown.",
        ))
    if financial.net_annual_savings_usd is not None and financial.net_annual_savings_usd <= 0:
        findings.append(finding("CON-11", "savings", pair, financial.evidence_ids))


def _obligation_findings(
    inputs: MigrationInputs, entities: tuple[str, ...], findings: list[Finding], *, consolidation: bool
) -> None:
    for required, records in ((True, inputs.required_integrations), (False, inputs.optional_integrations)):
        for record in records:
            record_id = record.source_record_id
            rule = ("CON-06" if required else "CON-08") if consolidation else "RET-01"
            findings.append(finding(
                rule, record_id, (*entities, record_id), (record.evidence_id,),
                message=f"{'Required' if required else 'Optional'} inbound integration {record_id} uses the source.",
                disposition=None if required else "ADVISORY", severity=None if required else "MEDIUM",
            ))
    for required, steps in ((True, inputs.required_steps), (False, inputs.optional_steps)):
        for step in steps:
            step_id = step.step.source_record_id
            rule = ("CON-06" if required else "CON-08") if consolidation else "RET-02"
            findings.append(finding(
                rule, step_id, (*entities, step_id), (step.step.evidence_id, step.process.evidence_id),
                message=f"{'Required' if required else 'Optional'} process step {step_id} uses the source.",
                disposition=None if required else "ADVISORY", severity=None if required else "MEDIUM",
            ))
