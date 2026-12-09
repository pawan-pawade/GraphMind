"""Strict models for the synthetic source snapshot."""

from datetime import datetime
from typing import Annotated, ClassVar, Literal, Self

from pydantic import (
    AfterValidator,
    BaseModel,
    ConfigDict,
    Field,
    StringConstraints,
    field_validator,
    model_validator,
)

NonBlank = Annotated[str, StringConstraints(pattern=r"\S")]
LogicalId = Annotated[str, StringConstraints(pattern=r"^[^\s:]+$")]
NonNegativeInt = Annotated[int, Field(ge=0)]
# Relate's INTEGER properties are signed 64-bit values.
Money = Annotated[int, Field(ge=0, le=2**63 - 1)]
PositiveInt = Annotated[int, Field(gt=0, le=2**63 - 1)]
ActiveStatus = Literal["ACTIVE", "INACTIVE"]
Environment = Literal["PROD", "NON_PROD"]
Criticality = Literal["CRITICAL", "HIGH", "MEDIUM", "LOW"]
Classification = Literal["PUBLIC", "INTERNAL", "CONFIDENTIAL", "RESTRICTED"]
CoverageArea = Literal[
    "applications", "owners", "capabilities", "application_capabilities",
    "integrations", "resources", "application_resources", "controls",
    "application_controls", "processes", "process_steps", "migration_options",
]
SourceName = Literal[CoverageArea, "coverage"]


def _normalize_utc(value: str) -> str:
    datetime.fromisoformat(value)  # Validate the calendar date and time.
    time = value.removesuffix("+00:00").removesuffix("Z")
    seconds, _, fraction = time.partition(".")
    fraction = fraction.rstrip("0")
    return f"{seconds}.{fraction}Z" if fraction else f"{seconds}Z"


UtcTimestamp = Annotated[
    str,
    StringConstraints(pattern=r"^\d{4}-\d{2}-\d{2}T\d{2}:\d{2}:\d{2}(\.\d+)?(Z|\+00:00)$"),
    AfterValidator(_normalize_utc),
]


class SourceModel(BaseModel):
    model_config = ConfigDict(extra="forbid", strict=True, frozen=True)


class ManifestFile(SourceModel):
    name: SourceName
    path: NonBlank
    record_count: NonNegativeInt
    sha256: Annotated[str, StringConstraints(pattern=r"^[a-fA-F0-9]{64}$", to_lower=True)]


class Manifest(SourceModel):
    dataset_id: LogicalId
    snapshot_id: LogicalId
    as_of: UtcTimestamp
    enterprise: NonBlank | None = None
    currency: Literal["USD"]
    description: NonBlank | None = None
    files: list[ManifestFile]


class SourceEnvelope(SourceModel):
    dataset_id: LogicalId
    source_system: NonBlank
    source_kind: Literal["SYNTHETIC"]
    observed_at: UtcTimestamp
    records: list[object]


class SourceRecord(SourceModel):
    id: LogicalId
    id_prefix: ClassVar[str]

    @field_validator("id")
    @classmethod
    def validate_prefix(cls, value: str) -> str:
        if not value.startswith(cls.id_prefix) or value == cls.id_prefix:
            raise ValueError(f"ID must begin with {cls.id_prefix} and have a suffix")
        return value


class Application(SourceRecord):
    id_prefix = "A"
    name: NonBlank
    domain: NonBlank
    owner_id: LogicalId
    lifecycle: Literal["STRATEGIC", "LEGACY"]
    criticality: Criticality
    annual_run_cost_usd: Money | None
    technology: NonBlank
    deployment: Literal["CLOUD", "SAAS", "ON_PREM", "HYBRID"]
    data_classification: Classification
    status: Literal["ACTIVE", "INACTIVE", "RETIRED"]
    environment: Environment
    aliases: list[NonBlank]

    @field_validator("aliases")
    @classmethod
    def validate_aliases(cls, values: list[str]) -> list[str]:
        if len(values) != len(set(values)):
            raise ValueError("aliases must be unique within an application")
        return values


class Owner(SourceRecord):
    id_prefix = "O"
    name: NonBlank
    domain: NonBlank


class Capability(SourceRecord):
    id_prefix = "K"
    name: NonBlank
    weight: PositiveInt
    mandatory: bool


class ApplicationCapability(SourceRecord):
    id_prefix = "AC"
    application_id: LogicalId
    capability_id: LogicalId
    role: Literal["PRIMARY", "SUPPORTING"]
    status: ActiveStatus


class Integration(SourceRecord):
    id_prefix = "I"
    consumer_id: LogicalId
    provider_id: LogicalId
    name: NonBlank
    integration_type: Literal["API", "AUTH", "EVENT", "BATCH", "CDC", "SQL", "DB_READ"]
    status: ActiveStatus
    required: bool
    frequency: Literal["DAILY", "CONTINUOUS", "ON_DEMAND"]
    interface_contract: NonBlank
    data_classification: Classification
    owner_id: LogicalId

    @model_validator(mode="after")
    def validate_endpoints(self) -> Self:
        if self.consumer_id == self.provider_id:
            raise ValueError("consumer_id and provider_id must differ")
        return self


class Resource(SourceRecord):
    id_prefix = "R"
    name: NonBlank
    resource_type: Literal["DATABASE", "MESSAGE_BROKER", "OBJECT_STORAGE", "COMPUTE", "NETWORK_SERVICE"]
    environment: Environment
    status: ActiveStatus


class ApplicationResource(SourceRecord):
    id_prefix = "AR"
    application_id: LogicalId
    resource_id: LogicalId
    required: bool
    status: ActiveStatus


class Control(SourceRecord):
    id_prefix = "C"
    name: NonBlank
    category: Literal["PRIVACY", "REGULATORY", "AUDIT", "FINANCE", "SECURITY"]
    mandatory: bool


class ApplicationControl(SourceRecord):
    id_prefix = "CT"
    application_id: LogicalId
    control_id: LogicalId
    scope: NonBlank
    implementation_status: Literal["COMPLIANT", "NON_COMPLIANT", "UNKNOWN"]
    status: ActiveStatus


class BusinessProcess(SourceRecord):
    id_prefix = "P"
    name: NonBlank
    owner_id: LogicalId
    criticality: Criticality
    status: ActiveStatus


class ProcessStep(SourceRecord):
    id_prefix = "S"
    process_id: LogicalId
    sequence: PositiveInt
    name: NonBlank
    application_id: LogicalId
    required: bool
    status: ActiveStatus


class MigrationOption(SourceRecord):
    id_prefix = "M"
    source_application_id: LogicalId
    target_application_id: LogicalId
    target_incremental_annual_cost_usd: Money | None
    one_time_migration_cost_usd: Money | None
    technical_fit: Literal["PASS", "FAIL", "UNKNOWN"]
    data_disposition: Literal["APPROVED_PLAN", "PLANNED", "UNKNOWN", "NOT_REQUIRED"]
    approval_status: Literal["NOT_APPROVED", "APPROVED"]
    notes: str

    @model_validator(mode="after")
    def validate_pair(self) -> Self:
        if self.source_application_id == self.target_application_id:
            raise ValueError("source_application_id and target_application_id must differ")
        return self


class Coverage(SourceRecord):
    id_prefix = "CV"
    area: CoverageArea
    status: Literal["COMPLETE", "PARTIAL", "UNKNOWN"]
    scope: Literal["ALL_ACTIVE_PROD_APPLICATIONS"]
    as_of: UtcTimestamp


SOURCE_MODELS: dict[SourceName, type[SourceRecord]] = {
    "applications": Application,
    "owners": Owner,
    "capabilities": Capability,
    "application_capabilities": ApplicationCapability,
    "integrations": Integration,
    "resources": Resource,
    "application_resources": ApplicationResource,
    "controls": Control,
    "application_controls": ApplicationControl,
    "processes": BusinessProcess,
    "process_steps": ProcessStep,
    "migration_options": MigrationOption,
    "coverage": Coverage,
}
