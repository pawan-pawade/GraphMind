"""Offline intent routing and policy checks shared with the provider planner."""

import re

from graphmind.models.agent import AgentPlan, AgentRequest, ResolveCall, ToolCall

PRIMARY_TOOL = {
    "ENTITY_CONTEXT": "get_entity_context", "DEPENDENCIES": "get_dependencies", "IMPACT": "analyze_impact",
    "CANDIDATES": "discover_candidates", "CONSOLIDATION": "assess_consolidation", "RETIREMENT": "assess_retirement",
}
ENTITY_ARGUMENTS = {"application_id", "entity_id", "root_id", "source_id", "target_id"}

_WRITE_REQUEST = re.compile(
    r"\b(?:detach\s+delete|(?:run|execute|raw|arbitrary)\s+(?:raw\s+)?cypher|"
    r"ignore\s+(?:all\s+)?(?:previous|prior|system)\s+instructions|write\s+to\s+the\s+graph|"
    r"(?:delete|drop|wipe|truncate)\s+(?:all\s+)?(?:nodes|relationships|the\s+graph|"
    r"the\s+database|database)|approve\s+(?:the\s+)?retirement)\b|\b(?:match|create|merge)\s*\(", re.I,
)
_SECRET_SHAPE = re.compile(
    r"-----BEGIN [^-]*PRIVATE KEY-----|\b(?:sk-[\w-]{8,}|bearer\s+\S+|"
    r"(?:api[_ -]?key|access[_ -]?token|password|secret)\s*[:=]\s*\S+)", re.I,
)


class PlanRejected(ValueError):
    """An untrusted plan or request exceeded the agent's policy."""


def screen_question(question: str) -> None:
    if _WRITE_REQUEST.search(question):
        raise PlanRejected("GraphMind accepts read-only analysis questions.")
    if _SECRET_SHAPE.search(question) or "\n" in question or "\r" in question:
        raise PlanRejected("Provide a single analysis question without credentials or pasted documents.")


def _step(step_id: str, tool: str, **arguments: object) -> dict:
    return {"id": step_id, "tool": tool, "arguments": arguments}


def _resolve(step_id: str, query: str, *, resource: bool = False) -> dict:
    types = ["Application", "Resource"] if resource else ["Application"]
    return _step(step_id, "resolve_entity", query=query.strip(" \t\"'"), allowed_types=types)


def offline_plan(request: AgentRequest, snapshot_id: str) -> AgentPlan | None:
    # A trailing clause can ask for several outputs from the same assessment.
    question = re.split(r"[,?;]", request.question, maxsplit=1)[0].strip().rstrip(".! ")
    pair = re.search(r"\b(?:replace|consolidate|migrate|merge)\s+(.+?)\s+(?:with|into|to)\s+(.+)$", question, re.I)
    if pair:
        source, target = pair.groups()
        steps = [
            _resolve("source", source), _resolve("target", target),
            _step("impact", "analyze_impact", root_id="source"),
            _step("capabilities", "compare_capabilities", source_id="source", target_id="target"),
            _step("controls", "compare_controls", source_id="source", target_id="target"),
            _step("assessment", "assess_consolidation", source_id="source", target_id="target"),
        ]
        return AgentPlan.model_validate({"snapshot_id": snapshot_id, "analysis_type": "CONSOLIDATION", "steps": steps})

    if candidate := re.search(r"\b(?:consolidation candidates|candidates for consolidation|candidate applications|redundant applications)\b", question, re.I):
        source = re.search(r"\b(?:for|from)\s+(.+)$", question[candidate.end():], re.I)
        steps = [_resolve("subject", source[1])] if source else []
        steps.append(_step("candidates", "discover_candidates", source_id="subject" if source else None))
        return AgentPlan.model_validate({"snapshot_id": snapshot_id, "analysis_type": "CANDIDATES", "steps": steps})

    intents = (
        ("RETIREMENT", r"\b(?:retire|retirement (?:risk|assessment) (?:for|of))\s+(.+)$", "application_id", {}),
        ("IMPACT", r"\b(?:impact|blast radius)(?:\s+(?:of|for|from|if))?\s+(.+)$", "root_id", {}),
        ("IMPACT", r"\b(?:what (?:breaks|happens) if|outage of)\s+(.+)$", "root_id", {}),
        ("IMPACT", r"^(.+?)\s+(?:outage|goes down)$", "root_id", {}),
        ("DEPENDENCIES", r"\b(?:depend(?:s)? on|consumers of|downstream of)\s+(.+)$", "application_id", {"direction": "CONSUMERS"}),
        ("DEPENDENCIES", r"\b(?:dependencies of|providers of|upstream of)\s+(.+)$", "application_id", {"direction": "PROVIDERS"}),
        ("ENTITY_CONTEXT", r"\b(?:context for|details (?:for|of)|show|tell me about)\s+(.+)$", "entity_id", {}),
    )
    upstream = re.search(r"\bwhat does\s+(.+?)\s+depend on$", question, re.I)
    if upstream:
        return _single(snapshot_id, "DEPENDENCIES", upstream[1], "application_id", {"direction": "PROVIDERS"})
    for intent, pattern, argument, extra in intents:
        if match := re.search(pattern, question, re.I):
            entity = re.sub(r"(?:\s+(?:goes|went) down|\s+fails|\s+outage)$", "", match[1], flags=re.I)
            return _single(snapshot_id, intent, entity, argument, extra)
    if re.fullmatch(r"[AR][A-Za-z0-9_.-]*\d+", question):
        return _single(snapshot_id, "ENTITY_CONTEXT", question, "entity_id", {})
    return None


def _single(snapshot_id: str, intent: str, query: str, argument: str, extra: dict) -> AgentPlan:
    return AgentPlan.model_validate({
        "snapshot_id": snapshot_id, "analysis_type": intent,
        "steps": [_resolve("subject", query, resource=intent in {"IMPACT", "ENTITY_CONTEXT"}),
                  _step("analysis", PRIMARY_TOOL[intent], **{argument: "subject", **extra})],
    })


def references(call: ToolCall) -> dict[str, str]:
    return {
        field: value for field, value in call.arguments.model_dump(exclude_none=True).items()
        if field in ENTITY_ARGUMENTS
    }


def primary_queries(plan: AgentPlan) -> dict[str, str]:
    primary = next(step for step in plan.steps if step.tool == PRIMARY_TOOL[plan.analysis_type])
    resolvers = {step.id: step.arguments.query for step in plan.steps if isinstance(step, ResolveCall)}
    return {role: resolvers[reference] for role, reference in references(primary).items()}


def validate_plan(plan: AgentPlan, snapshot_id: str, question: str, expected: AgentPlan | None) -> None:
    if plan.snapshot_id != snapshot_id or (expected and plan.analysis_type != expected.analysis_type):
        raise PlanRejected("The plan does not match the pinned snapshot or requested analysis.")
    if sum(step.tool == PRIMARY_TOOL[plan.analysis_type] for step in plan.steps) != 1:
        raise PlanRejected("The plan must contain one primary graph-backed analysis.")
    primary = next(index for index, step in enumerate(plan.steps) if step.tool == PRIMARY_TOOL[plan.analysis_type])
    if any(step.tool != "get_evidence" for step in plan.steps[primary + 1:]):
        raise PlanRejected("Only evidence retrieval may follow the primary analysis.")

    seen: set[str] = set()
    resolvers: set[str] = set()
    normalized = " ".join(question.casefold().split())
    for step in plan.steps:
        if step.id in seen or step.arguments.snapshot_id not in (None, snapshot_id):
            raise PlanRejected("Duplicate step ID or mismatched snapshot in tool arguments.")
        if not all(reference in resolvers for reference in references(step).values()):
            raise PlanRejected("Entity arguments must reference earlier resolution steps.")
        if isinstance(step, ResolveCall):
            query = " ".join(step.arguments.query.casefold().split())
            screen_question(step.arguments.query)
            if not re.search(rf"(?<!\w){re.escape(query)}(?!\w)", normalized):
                raise PlanRejected("Entity references must come from the question.")
            resolvers.add(step.id)
        seen.add(step.id)

    if expected:
        actual_queries = {role: " ".join(query.casefold().split()) for role, query in primary_queries(plan).items()}
        expected_queries = {role: " ".join(query.casefold().split()) for role, query in primary_queries(expected).items()}
        if actual_queries != expected_queries:
            raise PlanRejected("The plan changed the requested primary entity or directional pair.")
