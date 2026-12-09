"""Deterministic evaluations for capability gaps and scoped controls."""

from collections import defaultdict
from fractions import Fraction

from graphmind.graph.queries import Assignment
from graphmind.models.analysis import EvidenceCheck, Finding
from graphmind.models.decisions import CapabilityComparison, ControlComparison, ControlScope
from graphmind.services.coverage import CoverageReport
from graphmind.services.rules import CANDIDATE_THRESHOLD, finding

CAPABILITY_AREAS = ("applications", "capabilities", "application_capabilities")
CONTROL_AREAS = ("applications", "controls", "application_controls")


def assignment_references(item: Assignment) -> tuple[str, str]:
    return item.record.evidence_id, item.link.evidence_id


def capability_index(assignments: tuple[Assignment, ...]) -> dict[str, dict[str, Assignment]]:
    applications: dict[str, dict[str, Assignment]] = defaultdict(dict)
    for item in assignments:
        applications[item.application_id][item.record.source_record_id] = item
    return dict(applications)


def control_scope(item: Assignment) -> ControlScope:
    return ControlScope(item.record.source_record_id, item.link.source_record["scope"])


def _control_status(item: Assignment) -> str:
    return item.link.source_record["implementation_status"]


def consolidation_capabilities(
    source_id: str,
    target_id: str,
    source: dict[str, Assignment],
    comparison: CapabilityComparison,
    evidence_ids: tuple[str, ...],
    coverage: CoverageReport,
    findings: list[Finding],
) -> tuple[str, ...]:
    pair = (source_id, target_id)
    covered = coverage.covers(CAPABILITY_AREAS)
    references = coverage.references(CAPABILITY_AREAS)
    filters = {"role": "PRIMARY", "status": "ACTIVE", "environment": "PROD"}
    gaps = []
    if covered:
        for capability_id in comparison.missing_primary_ids:
            item = source[capability_id]
            refs = assignment_references(item)
            check = EvidenceCheck("SUPPORTS", target_id, {**filters, "capability_id": capability_id}, 0, references)
            if item.record.source_record["mandatory"]:
                gaps.append(capability_id)
                findings.append(finding("CON-01", capability_id, (*pair, capability_id), refs, checks=(check,)))
            else:
                findings.append(finding(
                    "CON-08", capability_id, (*pair, capability_id), refs,
                    message=f"Review disposition of nonmandatory primary capability {capability_id}.", checks=(check,),
                ))

        if not comparison.shared_primary_ids:
            check = EvidenceCheck(
                "SUPPORTS", target_id, {**filters, "capability_ids": comparison.source_primary_ids}, 0, references,
            )
            findings.append(finding(
                "CON-10", "overlap", pair, (*evidence_ids, *comparison.evidence_ids), checks=(check,),
            ))

    if comparison.union_weight and comparison.source_weight and Fraction(
        comparison.shared_weight, comparison.union_weight
    ) < CANDIDATE_THRESHOLD:
        findings.append(finding(
            "CON-08", "low-overlap", pair, (*evidence_ids, *comparison.evidence_ids),
            message="Observed weighted primary capability overlap is below the candidate threshold.",
        ))
    return tuple(gaps)


def consolidation_controls(
    source_id: str,
    target_id: str,
    assignments: tuple[Assignment, ...],
    coverage: CoverageReport,
    findings: list[Finding],
) -> tuple[ControlComparison, ...]:
    target = {control_scope(item): item for item in assignments if item.application_id == target_id}
    covered = coverage.covers(CONTROL_AREAS)
    references = coverage.references(CONTROL_AREAS)
    comparisons = []
    for item in assignments:
        if item.application_id != source_id or not item.record.source_record["mandatory"]:
            continue
        scope = control_scope(item)
        key = f"{scope.control_id}:{scope.scope}"
        entities = (source_id, target_id, scope.control_id)
        alternative = target.get(scope)
        status = _control_status(alternative) if alternative else None
        source_status = _control_status(item)
        refs = assignment_references(item) + (assignment_references(alternative) if alternative else ())
        checks = ()
        if alternative is None:
            checks = (EvidenceCheck(
                "IMPLEMENTS", target_id, {"control_id": scope.control_id, "scope": scope.scope, "status": "ACTIVE"},
                0, references,
            ),)

        if status == "COMPLIANT":
            outcome = "MATCHED"
        elif not covered or status == "UNKNOWN":
            outcome = "UNKNOWN"
        else:
            outcome = "GAP"
            findings.append(finding(
                "CON-02", key, entities, (*refs, *references), checks=checks,
                message=f"The target lacks compliant coverage for {scope.control_id}/{scope.scope}.",
            ))

        if not covered or source_status == "UNKNOWN" or status == "UNKNOWN":
            findings.append(finding(
                "CON-03", key, entities, (*refs, *references), checks=checks,
                message=f"Mandatory control evidence is incomplete for {scope.control_id}/{scope.scope}.",
            ))
        if source_status == "NON_COMPLIANT":
            findings.append(finding(
                "CON-02", f"source:{key}", entities, refs, disposition="ADVISORY", severity="MEDIUM",
                message=f"Remediate the source assignment for {scope.control_id}/{scope.scope} while preserving its scope.",
            ))
        comparisons.append(ControlComparison(
            scope, item.record.source_record["name"], source_status, status, outcome, tuple(sorted(set(refs))),
        ))
    return tuple(sorted(comparisons, key=lambda item: item.control))


def retirement_capabilities(
    source_id: str,
    capabilities: dict[str, dict[str, Assignment]],
    coverage: CoverageReport,
    findings: list[Finding],
) -> tuple[str, ...]:
    if not coverage.covers(CAPABILITY_AREAS):
        return ()
    alternatives = {capability for app_id, supported in capabilities.items() if app_id != source_id for capability in supported}
    unique = []
    for capability_id, item in sorted(capabilities.get(source_id, {}).items()):
        if capability_id in alternatives:
            continue
        check = EvidenceCheck(
            "SUPPORTS", source_id, {"exclude_application_id": source_id, "environment": "PROD",
                                   "status": "ACTIVE", "role": "PRIMARY", "capability_id": capability_id},
            0, coverage.references(CAPABILITY_AREAS),
        )
        entities = (source_id, capability_id)
        refs = assignment_references(item)
        if item.record.source_record["mandatory"]:
            findings.append(finding("RET-03", capability_id, entities, refs, checks=(check,)))
            unique.append(capability_id)
        else:
            findings.append(finding(
                "RET-06", capability_id, entities, refs, checks=(check,),
                message=f"Review disposition of nonmandatory primary capability {capability_id} with no alternative provider.",
            ))
    return tuple(unique)


def retirement_controls(
    source_id: str,
    assignments: tuple[Assignment, ...],
    coverage: CoverageReport,
    findings: list[Finding],
) -> tuple[ControlScope, ...]:
    alternatives: dict[ControlScope, list[Assignment]] = defaultdict(list)
    for item in assignments:
        if item.application_id != source_id:
            alternatives[control_scope(item)].append(item)

    sole = []
    for item in assignments:
        if item.application_id != source_id or not item.record.source_record["mandatory"]:
            continue
        scope = control_scope(item)
        key = f"{scope.control_id}:{scope.scope}"
        entities = (source_id, scope.control_id)
        refs = assignment_references(item)
        if _control_status(item) == "UNKNOWN":
            findings.append(finding(
                "RET-05", f"source:{key}", entities, refs,
                message=f"Source implementation status is unknown for {scope.control_id}/{scope.scope}.",
            ))

        matches = alternatives.get(scope, [])
        if any(_control_status(assignment) == "COMPLIANT" for assignment in matches):
            continue
        check = EvidenceCheck(
            "IMPLEMENTS", source_id, {"exclude_application_id": source_id, "environment": "PROD",
                                     "status": "ACTIVE", "control_id": scope.control_id, "scope": scope.scope,
                                     "implementation_status": "COMPLIANT"},
            0, coverage.references(CONTROL_AREAS),
        )
        unknown = tuple(assignment.link.evidence_id for assignment in matches if _control_status(assignment) == "UNKNOWN")
        if unknown:
            findings.append(finding(
                "RET-05", f"alternative:{key}", entities, (*refs, *unknown), checks=(check,),
                message=f"Alternative implementation status is unknown for {scope.control_id}/{scope.scope}.",
            ))
        elif coverage.covers(CONTROL_AREAS):
            sole.append(scope)
            findings.append(finding(
                "RET-04", key, entities, (*refs, *(assignment.link.evidence_id for assignment in matches)), checks=(check,),
                message=f"No other active PROD application has compliant coverage for {scope.control_id}/{scope.scope}.",
            ))
    return tuple(sorted(sole))
