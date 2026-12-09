"""Request and result types for snapshot-scoped dependency analysis."""

from dataclasses import dataclass
from typing import Annotated, Any, Generic, Literal, TypeVar
from uuid import uuid4

from pydantic import BaseModel, ConfigDict, Field, StringConstraints

EntityType = Literal["Application", "Resource"]
TraversalAnalysisType = Literal["ENTITY_CONTEXT", "DEPENDENCIES", "IMPACT"]
DecisionAnalysisType = Literal["CANDIDATES", "CONSOLIDATION", "RETIREMENT"]
AnalysisType = Literal[TraversalAnalysisType, DecisionAnalysisType]
Direction = Literal["PROVIDERS", "CONSUMERS"]
Completeness = Literal["COMPLETE", "PARTIAL", "UNKNOWN"]
ImpactClass = Literal["REQUIRED", "POTENTIAL_ONLY"]
ProcessImpact = Literal["REQUIRED", "POTENTIAL"]
NonBlank = Annotated[str, StringConstraints(strip_whitespace=True, min_length=1)]


class AnalysisRequest(BaseModel):
    model_config = ConfigDict(extra="forbid", strict=True, frozen=True)

    analysis_type: TraversalAnalysisType
    target_id: NonBlank
    request_id: NonBlank = Field(default_factory=lambda: str(uuid4()))
    snapshot_id: NonBlank | None = None
    question: str | None = None
    max_depth: int = Field(default=8, ge=1, le=8)


@dataclass(frozen=True)
class Evidence:
    evidence_id: str
    snapshot_id: str
    record_type: str
    source_file: str
    source_record_id: str
    source_system: str
    observed_at: str
    synthetic: bool
    source_record: dict[str, Any]


@dataclass(frozen=True)
class Entity:
    id: str
    name: str
    entity_type: EntityType
    status: str
    environment: str
    criticality: str | None
    evidence_id: str


@dataclass(frozen=True)
class Resolution:
    query: str
    snapshot_id: str
    status: Literal["RESOLVED", "NEEDS_CLARIFICATION"]
    candidates: tuple[Entity, ...]
    message: str | None = None
    truncated: bool = False


@dataclass(frozen=True)
class Link:
    start_id: str
    end_id: str
    link_id: str
    relationship: str
    integration_type: str | None
    status: str
    required: bool
    evidence_id: str


@dataclass(frozen=True)
class EvidencePath:
    node_ids: tuple[str, ...]
    link_ids: tuple[str, ...]
    relationships: tuple[str, ...]
    evidence_ids: tuple[str, ...]
    required: bool


@dataclass(frozen=True)
class ReachedApplication:
    application: Entity
    classification: ImpactClass
    minimum_hops: int
    paths: tuple[EvidencePath, ...]


@dataclass(frozen=True)
class TraversalData:
    direction: Direction
    direction_legend: str
    max_depth: int
    applications: tuple[ReachedApplication, ...]
    direct_ids: tuple[str, ...]
    direct_required_ids: tuple[str, ...]
    direct_optional_only_ids: tuple[str, ...]
    transitive_ids: tuple[str, ...]
    required_ids: tuple[str, ...]
    potential_only_ids: tuple[str, ...]
    minimum_hops: dict[str, int]
    direct_links: tuple[Link, ...]
    direct_integration_ids: tuple[str, ...]
    direct_resource_link_ids: tuple[str, ...]
    cycle_detected: bool
    visited_applications: int
    traversed_edges: int


@dataclass(frozen=True)
class RelatedRecord:
    record: dict[str, Any]
    assignment: dict[str, Any]
    evidence_ids: tuple[str, ...]


@dataclass(frozen=True)
class EntityContextData:
    details: dict[str, Any]
    owners: tuple[RelatedRecord, ...] = ()
    capabilities: tuple[RelatedRecord, ...] = ()
    controls: tuple[RelatedRecord, ...] = ()
    resources: tuple[RelatedRecord, ...] = ()
    process_steps: tuple[RelatedRecord, ...] = ()
    integrations: tuple[RelatedRecord, ...] = ()
    resource_dependents: tuple[RelatedRecord, ...] = ()
    includes_inactive_integrations: bool = False


@dataclass(frozen=True)
class AffectedStep:
    id: str
    name: str
    sequence: int
    application_id: str
    required: bool
    classification: ProcessImpact
    evidence_id: str


@dataclass(frozen=True)
class AffectedProcess:
    id: str
    name: str
    criticality: str
    owner_id: str | None
    classification: ProcessImpact
    steps: tuple[AffectedStep, ...]
    evidence_id: str


@dataclass(frozen=True)
class AffectedOwner:
    id: str
    name: str
    application_ids: tuple[str, ...]
    process_ids: tuple[str, ...]
    evidence_ids: tuple[str, ...]


@dataclass(frozen=True)
class ControlAssignment:
    application_id: str
    implementation_status: str
    evidence_id: str


@dataclass(frozen=True)
class AffectedControl:
    id: str
    name: str
    scope: str
    mandatory: bool
    assignments: tuple[ControlAssignment, ...]
    evidence_id: str


@dataclass(frozen=True)
class ImpactData:
    scenario: Literal["HYPOTHETICAL_OUTAGE"]
    traversal: TraversalData
    criticality_counts: dict[str, int]
    processes: tuple[AffectedProcess, ...]
    owners: tuple[AffectedOwner, ...]
    controls: tuple[AffectedControl, ...]


@dataclass(frozen=True)
class Limitation:
    code: str
    message: str
    evidence_ids: tuple[str, ...] = ()


@dataclass(frozen=True)
class EvidenceCheck:
    relationship: str
    target_id: str
    filters: dict[str, str | tuple[str, ...]]
    matched_count: int
    coverage_evidence_ids: tuple[str, ...]


@dataclass(frozen=True)
class Finding:
    finding_id: str
    rule_id: str
    severity: str
    status: str
    entity_ids: tuple[str, ...]
    message: str
    evidence_ids: tuple[str, ...]
    recommended_action: str
    checks: tuple[EvidenceCheck, ...] = ()


ResultData = TypeVar("ResultData")


@dataclass(frozen=True)
class AnalysisResult(Generic[ResultData]):
    assessment_id: str
    request_id: str
    analysis_type: AnalysisType
    snapshot_id: str
    as_of: str
    rule_version: str
    execution_mode: Literal["OFFLINE"]
    execution_status: Literal["COMPLETED", "PARTIAL", "NEEDS_CLARIFICATION"]
    resolved_entities: tuple[Entity, ...]
    resolution: Resolution | None
    structured_result: ResultData | None
    findings: tuple[Finding, ...]
    evidence: tuple[Evidence, ...]
    limitations: tuple[Limitation, ...]
    completeness: Completeness
    truncated: bool
    tool_trace: tuple[dict[str, object], ...]
    created_at: str
    elapsed_ms: float
