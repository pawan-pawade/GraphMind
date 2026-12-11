"""Run a bounded question, then publish only the application-owned assessment."""

import os
from datetime import UTC, datetime
from pathlib import Path
from time import perf_counter
from uuid import uuid4

from pydantic import ValidationError

from graphmind.agent.planner import PRIMARY_TOOL, PlanRejected, offline_plan, primary_queries, screen_question, validate_plan
from graphmind.agent.provider import ModelProvider, ProviderError, model_call
from graphmind.agent.render import explanation_payload, facts_for, render
from graphmind.agent.tools import ToolExecution, ToolRegistry
from graphmind.graph.assessments import AssessmentRepository
from graphmind.graph.relate import RelateGraph
from graphmind.graph.snapshots import GraphStateError, SnapshotRepository
from graphmind.models.agent import (
    MAX_MODEL_CALLS, MAX_TOOLS, AgentPlan, AgentRequest, AgentTurn, Clarification, Explanation,
    ExplanationSelection, ResolveCall, ToolError, ToolTrace,
)
from graphmind.models.analysis import Entity, Evidence, Finding, Limitation
from graphmind.models.serialization import canonical_json
from graphmind.services.rules import RULE_VERSION


def _screen(question: str) -> None:
    screen_question(question)
    for variable in ("GRAPHMIND_LLM_API_KEY", "OPENAI_API_KEY"):
        if (secret := os.getenv(variable)) and secret in question:
            raise PlanRejected("Provide an analysis question without credentials.")


class AgentApplication:
    def __init__(self, store: Path, provider: ModelProvider | None = None, configuration_error: str | None = None) -> None:
        self.store = store
        self.provider = provider
        self.configuration_error = configuration_error

    def ask(self, request: AgentRequest) -> AgentTurn:
        with RelateGraph(self.store, read_only=True) as reader:
            prior = self._prior(reader, request)
            snapshot_id = prior.snapshot_id if prior else request.snapshot_id
            snapshot = SnapshotRepository(reader).select(snapshot_id)
            tools = ToolRegistry(reader, snapshot, request.request_id)
            turn, save = _run(tools, request, self.provider, self.configuration_error, prior)

        if save:
            turn = turn.model_copy(update={"persisted": True})
            with RelateGraph(self.store) as writer:
                AssessmentRepository(writer).save(
                    request.model_dump(mode="json"), turn.model_dump(mode="json"), resumed_from=request.resume_id,
                )
        return turn

    @staticmethod
    def _prior(graph: RelateGraph, request: AgentRequest) -> AgentTurn | None:
        if not request.resume_id:
            return None
        history = AssessmentRepository(graph)
        record = history.get(request.resume_id)
        clarification = record.result.get("clarification")
        if record.status != "NEEDS_CLARIFICATION" or not clarification or not clarification.get("can_resume"):
            raise GraphStateError("INVALID_CLARIFICATION", "This assessment does not allow a clarification reply.")
        if request.snapshot_id not in (None, record.snapshot_id):
            raise GraphStateError("SNAPSHOT_MISMATCH", "Clarification must use the original snapshot.")
        if history.has_resume(request.resume_id):
            raise GraphStateError("CLARIFICATION_USED", "This clarification already has a reply.")
        return AgentTurn.model_validate_json(canonical_json(record.result))


def _plan_from_model(provider: ModelProvider, request: AgentRequest, snapshot: str, fallback: AgentPlan | None) -> AgentPlan:
    payload = {"question": request.question, "snapshot_id": snapshot}
    if fallback:
        payload["requested_analysis"] = fallback.analysis_type
        payload["primary_entity_phrases"] = primary_queries(fallback)
    raw = model_call(provider.plan, payload)
    plan = AgentPlan.model_validate_json(raw)
    validate_plan(plan, snapshot, request.question, fallback)
    return plan


def _run(
    tools: ToolRegistry, request: AgentRequest, provider: ModelProvider | None,
    configuration_error: str | None, prior: AgentTurn | None,
) -> tuple[AgentTurn, bool]:
    started = perf_counter()
    snapshot = tools.snapshot
    base = {
        "assessment_id": str(uuid4()), "request_id": request.request_id,
        "snapshot_id": snapshot.snapshot_id, "as_of": snapshot.as_of, "rule_version": RULE_VERSION,
        "created_at": datetime.now(UTC).isoformat().replace("+00:00", "Z"),
    }
    try:
        _screen(request.question)
    except PlanRejected as error:
        return AgentTurn(
            **base, analysis_type=None, execution_mode="OFFLINE", execution_status="ERROR",
            explanation=Explanation(text=str(error)), error=ToolError(code="REQUEST_REJECTED", message=str(error)),
            elapsed_ms=round((perf_counter() - started) * 1000, 3),
        ), False

    limitations: list[Limitation] = []
    model_calls = 0
    provider_valid = False
    allow_save = True
    if prior:
        plan, start, invalid_choice = _resume_plan(prior, request.question)
        model_calls = prior.model_calls
        if invalid_choice:
            message = "The reply did not select one of the offered entity IDs. Start a new question to try again."
            return AgentTurn(
                **base, analysis_type=plan.analysis_type, execution_mode="OFFLINE", execution_status="ERROR", plan=plan,
                resolved_entities=prior.resolved_entities, evidence=prior.evidence, tool_trace=prior.tool_trace,
                explanation=Explanation(text=message), error=ToolError(code="INVALID_CLARIFICATION", message=message),
                model_calls=model_calls, elapsed_ms=round((perf_counter() - started) * 1000, 3),
            ), True
    else:
        start = 0
        try:
            plan = offline_plan(request, snapshot.snapshot_id)
        except ValidationError:
            plan = None
        if request.mode == "LLM" and provider:
            model_calls = 1
            try:
                plan = _plan_from_model(provider, request, snapshot.snapshot_id, plan)
                provider_valid = True
            except (ValidationError, PlanRejected, ProviderError) as error:
                code = error.code if isinstance(error, ProviderError) else "MODEL_PLAN_REJECTED"
                limitations.append(Limitation(code, "The model plan was unavailable or invalid. Using the offline planner."))
                allow_save = False
        elif request.mode == "LLM":
            code = configuration_error or "PROVIDER_NOT_CONFIGURED"
            limitations.append(Limitation(code, "Model configuration is unavailable. Using the offline planner."))

    if plan is None:
        message = "Specify an application or resource and an impact, dependency, consolidation, retirement, or context question."
        return AgentTurn(
            **base, analysis_type=None, execution_mode="OFFLINE", execution_status="NEEDS_CLARIFICATION",
            explanation=Explanation(text=message), clarification=Clarification(message=message),
            limitations=limitations, model_calls=model_calls, elapsed_ms=round((perf_counter() - started) * 1000, 3),
        ), False

    trace = list(prior.tool_trace) if prior else []
    evidence: dict[str, Evidence] = {item.evidence_id: item for item in prior.evidence} if prior else {}
    bindings = _prior_bindings(trace)
    findings: dict[str, Finding] = {item.finding_id: item for item in prior.findings} if prior else {}
    primary: ToolExecution | None = None
    clarification: Clarification | None = None
    failure: ToolError | None = None
    incomplete = False
    truncated = False

    for call in plan.steps[start:]:
        if len(trace) >= MAX_TOOLS:
            truncated = incomplete = True
            limitations.append(Limitation("TOOL_LIMIT", "The turn reached its eight-tool limit."))
            break
        entry, outcome = tools.execute(call, bindings)
        trace.append(entry)
        _remember(evidence, outcome.evidence, snapshot.snapshot_id)
        warnings = outcome.response.warnings
        for warning in warnings:
            if warning not in limitations:
                limitations.append(warning)
        findings.update((item.finding_id, item) for item in outcome.findings)
        truncated |= outcome.response.truncated
        if call.tool == PRIMARY_TOOL[plan.analysis_type]:
            primary = outcome
            failure = outcome.response.error
        if outcome.status == "NEEDS_CLARIFICATION" and outcome.resolution:
            can_resume = not prior and isinstance(call, ResolveCall) and len(trace) < MAX_TOOLS and allow_save
            message = outcome.resolution.message or "Provide an exact application or resource ID."
            if prior:
                message += " The clarification round has ended. Start a new question to continue."
            clarification = Clarification(
                step_id=call.id, message=message, candidates=list(outcome.resolution.candidates), can_resume=can_resume,
            )
            break
        if isinstance(call, ResolveCall) and outcome.resolution and outcome.status == "COMPLETED":
            bindings[call.id] = outcome.resolution.candidates[0]
        if outcome.status in {"ERROR", "PARTIAL"}:
            incomplete = True
            if outcome.response.error:
                limitations.append(Limitation(outcome.response.error.code, f"{call.tool} could not complete."))

    data = primary.response.data if primary else None
    if primary:
        findings = {**{item.finding_id: item for item in primary.findings}, **findings}
    mode = "OFFLINE"
    if clarification:
        status = "NEEDS_CLARIFICATION"
        explanation = Explanation(text=clarification.message)
    elif data is not None:
        status = "PARTIAL" if incomplete else "COMPLETED"
        facts = facts_for(data, primary.response.evidence_ids, list(findings.values()))
        explanation = render(facts, data.get("decision"), evidence, snapshot.snapshot_id)
        if provider_valid and provider and facts and model_calls < MAX_MODEL_CALLS:
            model_calls += 1
            try:
                raw = model_call(provider.explain, explanation_payload(snapshot.snapshot_id, data, facts))
                selected = ExplanationSelection.model_validate_json(raw)
                explanation = render(facts, data.get("decision"), evidence, snapshot.snapshot_id, selected)
                mode = "LLM"
            except (ValidationError, PlanRejected, ProviderError) as error:
                code = error.code if isinstance(error, ProviderError) else "MODEL_EXPLANATION_REJECTED"
                limitations.append(Limitation(code, "The model explanation was unavailable or invalid. Using the offline explanation."))
                allow_save = False
    else:
        status = "PARTIAL" if truncated else "ERROR"
        failure = failure or ToolError(code="ANALYSIS_UNAVAILABLE", message="The primary graph analysis could not complete.")
        explanation = Explanation(text=failure.message)

    entities = {entity.id: entity for entity in bindings.values()}
    completeness = primary.response.completeness if primary and data is not None else "UNKNOWN"
    if incomplete and completeness == "COMPLETE":
        completeness = "PARTIAL"
    turn = AgentTurn(
        **base, analysis_type=plan.analysis_type, execution_mode=mode, execution_status=status,
        resolved_entities=list(entities.values()), structured_result=data, findings=list(findings.values()),
        evidence=[evidence[key] for key in sorted(evidence)], limitations=limitations, plan=plan,
        tool_trace=trace, explanation=explanation, clarification=clarification, error=failure,
        model_calls=model_calls, completeness=completeness, truncated=truncated,
        elapsed_ms=round((perf_counter() - started) * 1000, 3),
    )
    return turn, allow_save and (data is not None or clarification is not None or prior is not None)


def _resume_plan(prior: AgentTurn, reply: str) -> tuple[AgentPlan, int, bool]:
    assert prior.plan is not None and prior.clarification is not None
    original = prior.clarification
    steps = list(prior.plan.steps)
    start = next(index for index, step in enumerate(steps) if step.id == original.step_id)
    step = steps[start]
    assert isinstance(step, ResolveCall)
    invalid = bool(original.candidates and reply not in {entity.id for entity in original.candidates})
    steps[start] = step.model_copy(update={"arguments": step.arguments.model_copy(update={"query": reply})})
    return prior.plan.model_copy(update={"steps": steps}), start, invalid


def _prior_bindings(trace: list[ToolTrace]) -> dict[str, Entity]:
    return {
        row.step_id: Entity(**row.response.data["candidates"][0]) for row in trace
        if row.tool == "resolve_entity" and row.status == "COMPLETED" and row.response.data
    }


def _remember(known: dict[str, Evidence], records: tuple[Evidence, ...], snapshot: str) -> None:
    if any(item.snapshot_id != snapshot or not item.evidence_id.startswith(f"{snapshot}:") for item in records):
        raise GraphStateError("SNAPSHOT_MISMATCH", "Tool evidence did not match the pinned snapshot.")
    known.update((item.evidence_id, item) for item in records)
