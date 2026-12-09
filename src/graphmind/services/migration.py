"""Read inbound obligations and build an evidence-linked human migration plan."""

from dataclasses import dataclass

from graphmind.graph.queries import EntityFact, GraphQueries, ProcessStepUse
from graphmind.models.analysis import Evidence, ImpactData, Limitation, RelatedRecord
from graphmind.models.decisions import ActionStatus, MigrationAction
from graphmind.services.context import impact_context
from graphmind.services.traversal import traverse


@dataclass(frozen=True)
class MigrationInputs:
    required_integrations: tuple[Evidence, ...]
    optional_integrations: tuple[Evidence, ...]
    required_steps: tuple[ProcessStepUse, ...]
    optional_steps: tuple[ProcessStepUse, ...]
    application_owners: dict[str, Evidence]
    integration_owners: dict[str, Evidence]
    resources: tuple[RelatedRecord, ...]
    impact: ImpactData
    traversal_limitations: tuple[Limitation, ...]
    owner_limitations: tuple[Limitation, ...]


def migration_inputs(
    graph: GraphQueries,
    source: EntityFact,
    target: EntityFact | None,
    depth: int,
    evidence: dict[str, Evidence],
) -> MigrationInputs:
    source_id = source.entity.id
    walk = traverse(graph, source, "CONSUMERS", depth)
    evidence.update((record.evidence_id, record) for record in walk.evidence)
    impact = impact_context(graph, source, walk.data, evidence)

    incoming = tuple(record for record, _, direction in graph.integrations(source_id, False) if direction == "CONSUMERS")
    required_integrations = tuple(record for record in incoming if record.source_record["required"])
    optional_integrations = tuple(record for record in incoming if not record.source_record["required"])
    evidence.update((record.evidence_id, record) for record in incoming)
    integration_owners = graph.integration_owners([record.source_record_id for record in required_integrations])
    evidence.update((record.evidence_id, record) for record in integration_owners.values())

    steps = tuple(sorted(graph.process_steps([source_id]), key=lambda use: use.step.source_record_id))
    required_steps = tuple(use for use in steps if use.step.source_record["required"])
    optional_steps = tuple(use for use in steps if not use.step.source_record["required"])

    application_ids = [source_id, target.entity.id] if target else [source_id]
    owners = graph.application_assignments("owners", application_ids)
    application_owners = {assignment.application_id: assignment.record for assignment in owners}
    resources = graph.application_assignments("resources", [source_id])
    for item in (*owners, *resources):
        evidence[item.record.evidence_id] = item.record
        evidence[item.link.evidence_id] = item.link

    inventory = tuple(
        RelatedRecord(item.record.source_record, item.link.source_record, (item.record.evidence_id, item.link.evidence_id))
        for item in resources
    )

    missing_owners = []
    owned_apps = {application_id for owner in impact.owners for application_id in owner.application_ids}
    owned_apps.update(application_owners)
    affected = (source, target) if target else (source,)
    apps = {fact.entity.id: fact.entity.evidence_id for fact in affected}
    apps.update((app.application.id, app.application.evidence_id) for app in walk.data.applications)
    for app_id in sorted(apps.keys() - owned_apps):
        missing_owners.append(Limitation("OWNER_MISSING", f"No graph owner was found for {app_id}.", (apps[app_id],)))
    for record in required_integrations:
        if record.source_record_id not in integration_owners:
            missing_owners.append(Limitation(
                "OWNER_MISSING", f"No graph owner was found for integration {record.source_record_id}.",
                (record.evidence_id,),
            ))
    for process in impact.processes:
        if process.owner_id is None:
            missing_owners.append(Limitation(
                "OWNER_MISSING", f"No graph owner was found for process {process.id}.", (process.evidence_id,),
            ))

    return MigrationInputs(
        required_integrations, optional_integrations, required_steps, optional_steps,
        application_owners, integration_owners, inventory, impact, walk.limitations, tuple(missing_owners),
    )


def migration_plan(
    source: EntityFact,
    target: EntityFact | None,
    inputs: MigrationInputs,
    review_ids: tuple[str, ...],
    option: Evidence | None,
) -> tuple[MigrationAction, ...]:
    actions: list[MigrationAction] = []
    source_id = source.entity.id
    source_owner = inputs.application_owners.get(source_id)
    base = (source.evidence.evidence_id, target.evidence.evidence_id) if target else (source.evidence.evidence_id,)
    fit_evidence = (*base, option.evidence_id) if option else base

    def add(
        stage: int, key: str, description: str, owner: Evidence | None,
        references: tuple[str, ...], status: ActionStatus = "PLANNED",
    ) -> None:
        if owner:
            references = (*references, owner.evidence_id)
        actions.append(MigrationAction(
            len(actions) + 1, stage, key, description,
            owner.source_record_id if owner else None, owner.source_record["name"] if owner else "UNKNOWN",
            status, tuple(sorted(set(references))),
        ))

    add(1, "CAPABILITIES_AND_CONTROLS", "Review capability disposition and resolve mandatory capability and scoped control gaps.",
        source_owner, (*base, *review_ids))
    fit = "Validate target technical fit, data retention, and disposition." if target else "Validate data retention and disposition requirements."
    add(2, "FIT_AND_DISPOSITION", fit, source_owner, fit_evidence)

    destination = target.entity.id if target else "a reviewed alternative"
    for record in inputs.required_integrations:
        record_id = record.source_record_id
        add(3, f"INTEGRATION:{record_id}", f"Remap required inbound integration {record_id} to {destination} and verify its contract.",
            inputs.integration_owners.get(record_id), (*base, record.evidence_id), "UNVERIFIED")
    for use in inputs.required_steps:
        step_id = use.step.source_record_id
        add(3, f"PROCESS_STEP:{step_id}", f"Update process step {step_id} to use {destination} and test the revised workflow.",
            use.owner, (*base, use.step.evidence_id, use.process.evidence_id), "UNVERIFIED")

    for owner in inputs.impact.owners:
        affected = (*owner.application_ids, *owner.process_ids)
        actions.append(MigrationAction(
            len(actions) + 1, 4, f"NOTIFY:{owner.id}", f"Notify {owner.name} about {', '.join(affected)}.",
            owner.id, owner.name, "PLANNED", owner.evidence_ids,
        ))
    if not inputs.impact.owners or inputs.owner_limitations:
        add(4, "CONFIRM_REMAINING_OWNERS", "Confirm any unresolved application and process owners and notify them.",
            source_owner, (*base, *(ref for issue in inputs.owner_limitations for ref in issue.evidence_ids)))

    resource_evidence = tuple(ref for item in inputs.resources for ref in item.evidence_ids)
    add(5, "CUTOVER_TESTS", "Design cutover, reconciliation, and rollback tests. Confirm the disposition of current resources.",
        source_owner, (*fit_evidence, *resource_evidence))
    add(6, "HUMAN_APPROVAL", "Verify scoped controls including consent and retention where applicable. Obtain architecture, risk, and business approval.",
        source_owner, (*fit_evidence, *review_ids), "REQUIRES_APPROVAL")
    add(7, "EXTERNAL_RETIREMENT_HANDOFF", "Hand off external retirement only after human approvals and migration checks are complete.",
        source_owner, fit_evidence, "REQUIRES_APPROVAL")
    return tuple(actions)
