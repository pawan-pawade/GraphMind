"""Allowlisted integration changes for the synthetic demo."""

from typing import Annotated, Literal, Self

from pydantic import Field, model_validator

from graphmind.models.source import Integration, LogicalId, SourceModel, UtcTimestamp


class UpdateIntegration(SourceModel):
    operation: Literal["UPDATE"]
    dataset: Literal["integrations"]
    id: LogicalId
    set: Annotated[dict[str, object], Field(min_length=1)]

    @model_validator(mode="after")
    def allowed_fields(self) -> Self:
        if self.set.keys() - (Integration.model_fields.keys() - {"id"}):
            raise ValueError("UPDATE can only set known integration fields other than id")
        return self


class InsertIntegration(SourceModel):
    operation: Literal["INSERT"]
    dataset: Literal["integrations"]
    record: Integration


Operation = Annotated[UpdateIntegration | InsertIntegration, Field(discriminator="operation")]


class ChangeBatch(SourceModel):
    change_id: LogicalId
    base_snapshot_id: LogicalId
    new_snapshot_id: LogicalId
    observed_at: UtcTimestamp
    operations: Annotated[list[Operation], Field(min_length=1)]

    @model_validator(mode="after")
    def distinct_identities(self) -> Self:
        if self.base_snapshot_id == self.new_snapshot_id:
            raise ValueError("base and new snapshot IDs must differ")
        ids = [item.id if isinstance(item, UpdateIntegration) else item.record.id for item in self.operations]
        if len(set(ids)) != len(ids):
            raise ValueError("each integration ID can occur only once in a batch")
        return self
