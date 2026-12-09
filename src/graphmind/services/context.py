"""Entity details and the business context associated with graph reachability."""

from collections import Counter, defaultdict

from graphmind.graph.queries import Assignment, EntityFact, GraphQueries, ProcessStepUse
from graphmind.models.analysis import (
    AffectedControl, AffectedOwner, AffectedProcess, AffectedStep, ControlAssignment,
    EntityContextData, Evidence, ImpactData, ProcessImpact, RelatedRecord, TraversalData,
)


def _related(assignment: Assignment, evidence: dict[str, Evidence]) -> RelatedRecord:
    evidence[assignment.record.evidence_id] = assignment.record
    evidence[assignment.link.evidence_id] = assignment.link
    return RelatedRecord(
        assignment.record.source_record, assignment.link.source_record,
        tuple(sorted({assignment.record.evidence_id, assignment.link.evidence_id})),
    )


def _record_steps(steps: tuple[ProcessStepUse, ...], evidence: dict[str, Evidence]) -> None:
    for use in steps:
        evidence[use.step.evidence_id] = use.step
        evidence[use.process.evidence_id] = use.process
        if use.owner:
            evidence[use.owner.evidence_id] = use.owner


def entity_context(
    graph: GraphQueries, root: EntityFact, include_inactive: bool, evidence: dict[str, Evidence]
) -> EntityContextData:
    details = root.evidence.source_record
    if root.entity.entity_type == "Resource":
        dependents = graph.resource_dependents(root.entity.id)
        return EntityContextData(details, resource_dependents=tuple(_related(item, evidence) for item in dependents))

    application_id = root.entity.id
    assignments = {
        kind: tuple(_related(item, evidence) for item in graph.application_assignments(kind, [application_id]))
        for kind in ("owners", "capabilities", "controls", "resources")
    }
    step_uses = graph.process_steps([application_id])
    _record_steps(step_uses, evidence)
    steps = tuple(
        RelatedRecord(use.step.source_record, {"process": use.process.source_record},
                      (use.step.evidence_id, use.process.evidence_id))
        for use in step_uses
    )
    integrations = []
    for fact, peer, direction in graph.integrations(application_id, include_inactive):
        evidence[fact.evidence_id] = fact
        integrations.append(RelatedRecord(
            fact.source_record, {"peer_id": peer, "direction": direction}, (fact.evidence_id,),
        ))
    return EntityContextData(
        details, **assignments, process_steps=steps, integrations=tuple(integrations),
        includes_inactive_integrations=include_inactive,
    )


def _processes(
    uses: tuple[ProcessStepUse, ...], required_apps: set[str]
) -> tuple[AffectedProcess, ...]:
    grouped: dict[str, list[AffectedStep]] = defaultdict(list)
    process_facts = {}
    owner_ids = {}
    for use in uses:
        step = use.step.source_record
        process_id = use.process.source_record_id
        process_facts[process_id] = use.process
        owner_ids[process_id] = use.owner.source_record_id if use.owner else None
        classification: ProcessImpact = "REQUIRED" if step["required"] and use.application_id in required_apps else "POTENTIAL"
        grouped[process_id].append(AffectedStep(
            step["id"], step["name"], step["sequence"], use.application_id,
            step["required"], classification, use.step.evidence_id,
        ))

    result = []
    for process_id, steps in sorted(grouped.items()):
        process = process_facts[process_id]
        classification = "REQUIRED" if any(step.classification == "REQUIRED" for step in steps) else "POTENTIAL"
        result.append(AffectedProcess(
            process_id, process.source_record["name"], process.source_record["criticality"],
            owner_ids[process_id], classification, tuple(steps), process.evidence_id,
        ))
    return tuple(result)


def _owners(assignments: tuple[Assignment, ...], steps: tuple[ProcessStepUse, ...]) -> tuple[AffectedOwner, ...]:
    records = {}
    app_ids: dict[str, set[str]] = defaultdict(set)
    process_ids: dict[str, set[str]] = defaultdict(set)
    references: dict[str, set[str]] = defaultdict(set)

    for assignment in assignments:
        owner = assignment.record.source_record_id
        records[owner] = assignment.record
        app_ids[owner].add(assignment.application_id)
        references[owner].update((assignment.record.evidence_id, assignment.link.evidence_id))
    for use in steps:
        if use.owner:
            owner = use.owner.source_record_id
            records[owner] = use.owner
            process_ids[owner].add(use.process.source_record_id)
            references[owner].update((use.owner.evidence_id, use.process.evidence_id, use.step.evidence_id))

    return tuple(
        AffectedOwner(
            owner_id, record.source_record["name"], tuple(sorted(app_ids[owner_id])),
            tuple(sorted(process_ids[owner_id])), tuple(sorted(references[owner_id])),
        )
        for owner_id, record in sorted(records.items())
    )


def _controls(assignments: tuple[Assignment, ...]) -> tuple[AffectedControl, ...]:
    records = {}
    grouped: dict[tuple[str, str], list[ControlAssignment]] = defaultdict(list)
    for assignment in assignments:
        key = (assignment.record.source_record_id, assignment.link.source_record["scope"])
        records[key] = assignment.record
        grouped[key].append(ControlAssignment(
            assignment.application_id, assignment.link.source_record["implementation_status"],
            assignment.link.evidence_id,
        ))

    return tuple(
        AffectedControl(
            key[0], records[key].source_record["name"], key[1], records[key].source_record["mandatory"],
            tuple(assignments), records[key].evidence_id,
        )
        for key, assignments in sorted(grouped.items())
    )


def impact_context(
    graph: GraphQueries, root: EntityFact, traversal: TraversalData, evidence: dict[str, Evidence]
) -> ImpactData:
    apps = set(traversal.minimum_hops)
    required = set(traversal.required_ids)
    if root.entity.entity_type == "Application":
        apps.add(root.entity.id)
        required.add(root.entity.id)

    application_ids = sorted(apps)
    steps = graph.process_steps(application_ids)
    _record_steps(steps, evidence)
    owners = graph.application_assignments("owners", application_ids)
    controls = graph.application_assignments("controls", application_ids)
    for assignment in (*owners, *controls):
        evidence[assignment.record.evidence_id] = assignment.record
        evidence[assignment.link.evidence_id] = assignment.link

    counts = Counter(app.application.criticality for app in traversal.applications if app.application.criticality)
    return ImpactData(
        "HYPOTHETICAL_OUTAGE", traversal, dict(sorted(counts.items())),
        _processes(steps, required), _owners(owners, steps), _controls(controls),
    )
