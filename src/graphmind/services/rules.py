"""The versioned registry of deterministic portfolio rule metadata."""

from dataclasses import dataclass
from fractions import Fraction
from types import MappingProxyType
from typing import Literal

from graphmind.models.analysis import EvidenceCheck, Finding
from graphmind.models.decisions import ConsolidationDecision, RetirementDecision

RULE_VERSION = "1.0"
CANDIDATE_THRESHOLD = Fraction(1, 2)
Disposition = Literal["HARD_BLOCKER", "UNKNOWN", "MIGRATION_REQUIRED", "ADVISORY", "INVENTORY"]


@dataclass(frozen=True)
class Rule:
    disposition: Disposition
    severity: str
    message: str
    action: str


RULES = MappingProxyType({
    "CON-01": Rule("HARD_BLOCKER", "HIGH", "The target lacks a mandatory primary capability.",
                   "Provide and validate equivalent primary capability coverage."),
    "CON-02": Rule("HARD_BLOCKER", "CRITICAL", "The target lacks compliant coverage for a mandatory scoped control.",
                   "Implement and validate the exact control scope with the risk and control owners."),
    "CON-03": Rule("UNKNOWN", "HIGH", "Mandatory scoped control evidence is incomplete.",
                   "Verify scoped control coverage and implementation status."),
    "CON-04": Rule("HARD_BLOCKER", "HIGH", "The directional migration option failed technical fit.",
                   "Resolve the recorded technical fit failure or review a different target."),
    "CON-05": Rule("UNKNOWN", "HIGH", "Directional migration or data disposition evidence is incomplete.",
                   "Validate the directional migration option, technical fit, and data disposition."),
    "CON-06": Rule("MIGRATION_REQUIRED", "HIGH", "A required inbound integration or process step needs migration.",
                   "Map the dependency to the proposed target and test the new path."),
    "CON-07": Rule("MIGRATION_REQUIRED", "MEDIUM", "The data disposition plan still requires approval.",
                   "Validate retention and obtain disposition approval."),
    "CON-08": Rule("ADVISORY", "MEDIUM", "Review this capability or optional dependency during planning.",
                   "Record and agree its disposition with the responsible owner."),
    "CON-09": Rule("UNKNOWN", "HIGH", "Required assessment evidence is incomplete.",
                   "Close the evidence gap before relying on the assessment."),
    "CON-10": Rule("HARD_BLOCKER", "HIGH", "The pair has no shared active primary capabilities.",
                   "Evaluate a target with relevant primary capability coverage."),
    "CON-11": Rule("ADVISORY", "MEDIUM", "There are no positive estimated net annual savings.",
                   "Review the business case and migration assumptions."),
    "RET-01": Rule("HARD_BLOCKER", "HIGH", "An active required inbound integration still depends on the application.",
                   "Remediate and test the inbound dependency before retirement review."),
    "RET-02": Rule("HARD_BLOCKER", "HIGH", "An active required process step still uses the application.",
                   "Update and validate the process step with its owner."),
    "RET-03": Rule("HARD_BLOCKER", "HIGH", "No other active PROD application provides this mandatory primary capability.",
                   "Establish and verify an alternative primary provider."),
    "RET-04": Rule("HARD_BLOCKER", "CRITICAL", "No other active PROD application has a compliant assignment for this mandatory scope.",
                   "Establish and verify compliant coverage of the exact control scope."),
    "RET-05": Rule("UNKNOWN", "HIGH", "Required retirement evidence is incomplete.",
                   "Resolve the missing evidence with the application and control owners."),
    "RET-06": Rule("ADVISORY", "MEDIUM", "This dependency or resource requires a disposition review.",
                   "Confirm the disposition with the responsible team."),
})

_ORDER = {"HARD_BLOCKER": 0, "UNKNOWN": 1, "MIGRATION_REQUIRED": 2, "ADVISORY": 3, "INVENTORY": 4}


def finding(
    rule_id: str,
    key: str,
    entities: tuple[str, ...],
    evidence_ids: tuple[str, ...],
    *,
    message: str | None = None,
    disposition: Disposition | None = None,
    severity: str | None = None,
    checks: tuple[EvidenceCheck, ...] = (),
) -> Finding:
    rule = RULES[rule_id]
    references = {*evidence_ids, *(ref for check in checks for ref in check.coverage_evidence_ids)}
    return Finding(
        f"{rule_id}:{key}", rule_id, severity or rule.severity, disposition or rule.disposition,
        entities, message or rule.message, tuple(sorted(references)), rule.action, checks,
    )


def order_findings(findings: list[Finding]) -> tuple[Finding, ...]:
    return tuple(sorted(findings, key=lambda item: (_ORDER[item.status], item.finding_id)))


def consolidation_decision(findings: list[Finding]) -> ConsolidationDecision:
    dispositions = {item.status for item in findings}
    if "HARD_BLOCKER" in dispositions:
        return "BLOCKED"
    if "UNKNOWN" in dispositions:
        return "INSUFFICIENT_EVIDENCE"
    if "MIGRATION_REQUIRED" in dispositions:
        return "CONDITIONAL"
    return "READY_FOR_PLANNING"


def retirement_decision(findings: list[Finding]) -> RetirementDecision:
    dispositions = {item.status for item in findings}
    if "HARD_BLOCKER" in dispositions:
        return "BLOCKED"
    if "UNKNOWN" in dispositions:
        return "INSUFFICIENT_EVIDENCE"
    if "ADVISORY" in dispositions:
        return "REVIEW_REQUIRED"
    return "READY_FOR_REVIEW"
