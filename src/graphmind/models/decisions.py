"""Typed requests and results for portfolio decisions."""

from dataclasses import dataclass
from decimal import Decimal
from typing import Literal
from uuid import uuid4

from pydantic import BaseModel, ConfigDict, Field

from graphmind.models.analysis import ImpactData, NonBlank, RelatedRecord

ConsolidationDecision = Literal["BLOCKED", "INSUFFICIENT_EVIDENCE", "CONDITIONAL", "READY_FOR_PLANNING"]
RetirementDecision = Literal["BLOCKED", "INSUFFICIENT_EVIDENCE", "REVIEW_REQUIRED", "READY_FOR_REVIEW"]
ActionStatus = Literal["PLANNED", "UNVERIFIED", "REQUIRES_APPROVAL"]


class DecisionRequest(BaseModel):
    model_config = ConfigDict(extra="forbid", strict=True, frozen=True)

    request_id: NonBlank = Field(default_factory=lambda: str(uuid4()))
    snapshot_id: NonBlank | None = None
    question: str | None = None
    max_depth: int = Field(default=8, ge=1, le=8)


class CandidatesRequest(DecisionRequest):
    source_id: NonBlank | None = None


class ConsolidationRequest(DecisionRequest):
    source_id: NonBlank
    target_id: NonBlank


class RetirementRequest(DecisionRequest):
    application_id: NonBlank


@dataclass(frozen=True)
class CapabilityComparison:
    source_primary_ids: tuple[str, ...]
    target_primary_ids: tuple[str, ...]
    shared_primary_ids: tuple[str, ...]
    weighted_overlap: Decimal | None
    source_coverage: Decimal | None
    overlap_percent: Decimal | None
    coverage_percent: Decimal | None
    shared_weight: int
    union_weight: int
    source_weight: int
    missing_primary_ids: tuple[str, ...]
    evidence_ids: tuple[str, ...]


@dataclass(frozen=True)
class Candidate:
    source_id: str
    target_id: str
    source_name: str
    target_name: str
    weighted_overlap: Decimal
    source_coverage: Decimal
    overlap_percent: Decimal
    coverage_percent: Decimal
    observed_capability_gaps: tuple[str, ...]
    mandatory_capability_gaps: tuple[str, ...]
    technical_fit: str | None
    evidence_ids: tuple[str, ...]


@dataclass(frozen=True)
class CandidateDiscovery:
    candidates: tuple[Candidate, ...]
    overlap_threshold: Decimal
    unscored_source_ids: tuple[str, ...]


@dataclass(frozen=True, order=True)
class ControlScope:
    control_id: str
    scope: str


@dataclass(frozen=True)
class ControlComparison:
    control: ControlScope
    name: str
    source_status: str
    target_status: str | None
    outcome: Literal["MATCHED", "GAP", "UNKNOWN"]
    evidence_ids: tuple[str, ...]


@dataclass(frozen=True)
class FinancialEstimate:
    currency: str
    gross_avoided_annual_cost_usd: int | None
    target_incremental_annual_cost_usd: int | None
    net_annual_savings_usd: int | None
    one_time_migration_cost_usd: int | None
    payback_months_display: Decimal | None
    three_year_net_benefit_usd: int | None
    unavailable_reasons: dict[str, str]
    assumptions: tuple[str, ...]
    evidence_ids: tuple[str, ...]


@dataclass(frozen=True)
class MigrationAction:
    order: int
    stage: int
    action_id: str
    description: str
    responsible_team_id: str | None
    responsible_team: str
    status: ActionStatus
    evidence_ids: tuple[str, ...]


@dataclass(frozen=True)
class ConsolidationData:
    source_id: str
    target_id: str
    decision: ConsolidationDecision
    capabilities: CapabilityComparison
    mandatory_capability_gaps: tuple[str, ...]
    mandatory_control_gaps: tuple[ControlScope, ...]
    scoped_controls: tuple[ControlComparison, ...]
    migration_option_id: str | None
    technical_fit: str | None
    data_disposition: str | None
    recorded_approval_status: str | None
    required_inbound_integration_ids: tuple[str, ...]
    optional_inbound_integration_ids: tuple[str, ...]
    required_process_step_ids: tuple[str, ...]
    optional_process_step_ids: tuple[str, ...]
    financial: FinancialEstimate
    impact: ImpactData
    resource_inventory: tuple[RelatedRecord, ...]
    migration_plan: tuple[MigrationAction, ...]
    human_approval_required: bool = True
    execution_authorized: bool = False


@dataclass(frozen=True)
class RetirementData:
    application_id: str
    decision: RetirementDecision
    required_inbound_integration_ids: tuple[str, ...]
    optional_inbound_integration_ids: tuple[str, ...]
    required_process_step_ids: tuple[str, ...]
    optional_process_step_ids: tuple[str, ...]
    unique_mandatory_capabilities: tuple[str, ...]
    sole_mandatory_controls: tuple[ControlScope, ...]
    resource_inventory: tuple[RelatedRecord, ...]
    impact: ImpactData
    migration_plan: tuple[MigrationAction, ...]
    human_approval_required: bool = True
    execution_authorized: bool = False
