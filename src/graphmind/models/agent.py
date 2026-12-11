"""Strict agent plan, tool input, and assessment contracts."""

from typing import Annotated, Any, Literal
from uuid import uuid4

from pydantic import BaseModel, ConfigDict, Field, StringConstraints

from graphmind.models.analysis import AnalysisType, Completeness, Direction, Entity, EntityType, Evidence, Finding, Limitation

MAX_TOOLS = 8
MAX_MODEL_CALLS = 2
MODEL_TIMEOUT_SECONDS = 30
AgentMode = Literal["OFFLINE", "LLM"]
AgentStatus = Literal["COMPLETED", "PARTIAL", "NEEDS_CLARIFICATION", "ERROR"]
StepID = Annotated[str, StringConstraints(pattern=r"^[a-z][a-z0-9_]{0,23}$")]
Text = Annotated[str, StringConstraints(strip_whitespace=True, min_length=1, max_length=1000)]


class AgentModel(BaseModel):
    model_config = ConfigDict(extra="forbid", strict=True, frozen=True)


class AgentRequest(AgentModel):
    question: Text
    snapshot_id: Text | None = None
    mode: AgentMode = "OFFLINE"
    resume_id: Text | None = None
    request_id: str = Field(default_factory=lambda: str(uuid4()))


class Arguments(AgentModel):
    snapshot_id: Text | None = None


class ResolveArgs(Arguments):
    query: Text
    allowed_types: Annotated[list[EntityType], Field(min_length=1, max_length=2)]


class ContextArgs(Arguments):
    entity_id: StepID


class DependencyArgs(Arguments):
    application_id: StepID
    direction: Direction = "PROVIDERS"
    max_depth: int = Field(default=8, ge=1, le=8)


class ImpactArgs(Arguments):
    root_id: StepID
    max_depth: int = Field(default=8, ge=1, le=8)


class CandidateArgs(Arguments):
    source_id: StepID | None = None


class PairArgs(Arguments):
    source_id: StepID
    target_id: StepID


class ConsolidationArgs(PairArgs):
    max_depth: int = Field(default=8, ge=1, le=8)


class RetirementArgs(Arguments):
    application_id: StepID
    max_depth: int = Field(default=8, ge=1, le=8)


class EvidenceArgs(Arguments):
    evidence_ids: Annotated[list[Text], Field(min_length=1, max_length=20)]


class Call(AgentModel):
    id: StepID


class ResolveCall(Call):
    tool: Literal["resolve_entity"]
    arguments: ResolveArgs


class ContextCall(Call):
    tool: Literal["get_entity_context"]
    arguments: ContextArgs


class DependencyCall(Call):
    tool: Literal["get_dependencies"]
    arguments: DependencyArgs


class ImpactCall(Call):
    tool: Literal["analyze_impact"]
    arguments: ImpactArgs


class CandidateCall(Call):
    tool: Literal["discover_candidates"]
    arguments: CandidateArgs


class CapabilitiesCall(Call):
    tool: Literal["compare_capabilities"]
    arguments: PairArgs


class ControlsCall(Call):
    tool: Literal["compare_controls"]
    arguments: PairArgs


class ConsolidationCall(Call):
    tool: Literal["assess_consolidation"]
    arguments: ConsolidationArgs


class RetirementCall(Call):
    tool: Literal["assess_retirement"]
    arguments: RetirementArgs


class EvidenceCall(Call):
    tool: Literal["get_evidence"]
    arguments: EvidenceArgs


ToolCall = Annotated[
    ResolveCall | ContextCall | DependencyCall | ImpactCall | CandidateCall | CapabilitiesCall
    | ControlsCall | ConsolidationCall | RetirementCall | EvidenceCall,
    Field(discriminator="tool"),
]


class AgentPlan(AgentModel):
    snapshot_id: Text
    analysis_type: AnalysisType
    steps: Annotated[list[ToolCall], Field(min_length=1, max_length=MAX_TOOLS)]


class ToolError(AgentModel):
    code: str
    message: str
    retryable: bool = False


class ToolResponse(AgentModel):
    data: dict[str, Any] | None = None
    evidence_ids: list[str] = Field(default_factory=list)
    warnings: list[Limitation] = Field(default_factory=list)
    completeness: Completeness = "UNKNOWN"
    truncated: bool = False
    elapsed_ms: float = 0.0
    error: ToolError | None = None


class ToolTrace(AgentModel):
    step_id: str
    tool: str
    parameters: dict[str, Any]
    status: AgentStatus
    row_count: int
    elapsed_ms: float
    response: ToolResponse


class Clarification(AgentModel):
    step_id: str | None = None
    message: str
    candidates: list[Entity] = Field(default_factory=list)
    can_resume: bool = False


class CitedFact(AgentModel):
    fact_id: Text
    evidence_ids: Annotated[list[Text], Field(min_length=1, max_length=12)]


class ExplanationSelection(AgentModel):
    decision: Literal[
        "BLOCKED", "INSUFFICIENT_EVIDENCE", "CONDITIONAL", "READY_FOR_PLANNING", "REVIEW_REQUIRED", "READY_FOR_REVIEW",
    ] | None
    facts: Annotated[list[CitedFact], Field(min_length=1, max_length=6)]


class Explanation(AgentModel):
    text: str
    evidence_ids: list[str] = Field(default_factory=list)


class AgentTurn(AgentModel):
    assessment_id: str
    request_id: str
    analysis_type: AnalysisType | None
    snapshot_id: str
    as_of: str
    rule_version: str
    execution_mode: AgentMode
    execution_status: AgentStatus
    resolved_entities: list[Entity] = Field(default_factory=list)
    structured_result: dict[str, Any] | None = None
    findings: list[Finding] = Field(default_factory=list)
    evidence: list[Evidence] = Field(default_factory=list)
    limitations: list[Limitation] = Field(default_factory=list)
    plan: AgentPlan | None = None
    tool_trace: list[ToolTrace] = Field(default_factory=list)
    explanation: Explanation
    clarification: Clarification | None = None
    error: ToolError | None = None
    model_calls: int = 0
    completeness: Completeness = "UNKNOWN"
    truncated: bool = False
    persisted: bool = False
    created_at: str
    elapsed_ms: float
