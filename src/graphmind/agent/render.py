"""Render evidence-backed facts selected by the application or the model."""

from dataclasses import dataclass
from decimal import Decimal

from graphmind.agent.planner import PlanRejected
from graphmind.models.agent import Explanation, ExplanationSelection
from graphmind.models.analysis import Evidence, Finding


@dataclass(frozen=True)
class Fact:
    id: str
    text: str
    evidence_ids: tuple[str, ...]
    values: dict[str, str | int | None]


def facts_for(data: dict, evidence_ids: list[str], findings: list[Finding]) -> list[Fact]:
    # Only application-generated values and IDs leave the local renderer.
    refs = tuple(evidence_ids[:6])
    facts = []
    if decision := data.get("decision"):
        deciding = tuple(dict.fromkeys(
            ref for finding in findings if finding.rule_id.startswith(("CON-", "RET-")) for ref in finding.evidence_ids
        ))
        facts.append(Fact("assessment_decision", f"Assessment: {decision}.", deciding[:8] or refs, {"decision": decision}))
    if financial := data.get("financial"):
        savings = financial["net_annual_savings_usd"]
        months = financial["payback_months_display"]
        net_text = "Estimated net annual savings are unknown." if savings is None else f"Estimated net annual savings are USD {savings:,}."
        payback = f" Estimated payback is {months} months." if months is not None else " Payback is unavailable."
        facts.append(Fact("financial_estimate", net_text + payback, tuple(financial["evidence_ids"]), {
            "net_annual_savings_usd": savings, "payback_months": months,
        }))

    traversal = data.get("traversal") or data.get("impact", {}).get("traversal")
    if traversal is None and "required_ids" in data:
        traversal = data
    if traversal is not None:
        required = len(traversal["required_ids"])
        potential = len(traversal["potential_only_ids"])
        path_refs = tuple(dict.fromkeys(
            reference for app in traversal["applications"] for path in app["paths"][:1] for reference in path["evidence_ids"]
        ))
        scope = "Modeled impact" if "direction" not in data else "Dependency traversal"
        facts.append(Fact("reachability", f"{scope} found {required} required and {potential} potential-only applications.",
                          path_refs[:6] or refs, {"required": required, "potential_only": potential}))
    if "candidates" in data:
        count = len(data["candidates"])
        leading = data["candidates"][:1]
        text = f"The ranking contains {count} consolidation candidates."
        if leading:
            pair = leading[0]
            text += f" {pair['source_id']} → {pair['target_id']} ranks first with {Decimal(pair['overlap_percent']):.1f}% overlap."
        facts.append(Fact("candidate_ranking", text, tuple(leading[0]["evidence_ids"][:6]) if leading else refs, {"count": count}))
    if "details" in data:
        details = data["details"]
        facts.append(Fact("entity_context", f"Retrieved the graph context for {details['id']}.", refs, {}))

    for finding in findings[:12]:
        if finding.evidence_ids:
            facts.append(Fact(finding.finding_id, finding.message, finding.evidence_ids[:12], {"rule": finding.rule_id, "status": finding.status}))
    return [fact for fact in facts if fact.evidence_ids]


def explanation_payload(snapshot: str, data: dict, facts: list[Fact]) -> dict:
    return {
        "snapshot_id": snapshot, "decision": data.get("decision"),
        "facts": [{"fact_id": fact.id, "values": fact.values, "evidence_ids": list(fact.evidence_ids)} for fact in facts],
    }


def render(
    facts: list[Fact], decision: str | None, known: dict[str, Evidence], snapshot: str,
    selection: ExplanationSelection | None = None,
) -> Explanation:
    catalog = {fact.id: fact for fact in facts}
    if selection is not None and selection.decision != decision:
        raise PlanRejected("The explanation conflicts with the deterministic decision.")
    selected = (
        [(item.fact_id, item.evidence_ids) for item in selection.facts] if selection
        else [(fact.id, list(fact.evidence_ids)) for fact in facts[:6]]
    )
    lines = []
    used: dict[str, None] = {}
    seen = set()
    for key, refs in selected:
        fact = catalog.get(key)
        if fact is None or key in seen or any(
            ref not in fact.evidence_ids or ref not in known or known[ref].snapshot_id != snapshot for ref in refs
        ):
            raise PlanRejected("The explanation cited an unavailable fact or evidence reference.")
        seen.add(key)
        used.update(dict.fromkeys(refs))
        lines.append(f"{fact.text} " + " ".join(f"[{ref}]" for ref in refs))
    return Explanation(text="\n".join(lines) or "The graph returned no citable findings for this result.", evidence_ids=list(used))
