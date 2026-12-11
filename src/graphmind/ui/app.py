"""Streamlit workspaces for the local GraphMind store."""

import argparse
import json
import os
from dataclasses import asdict, dataclass
from pathlib import Path

import relate
import streamlit as st
from pydantic import ValidationError

from graphmind.agent.orchestrator import AgentApplication
from graphmind.agent.provider import ChatProvider, ProviderError
from graphmind.graph.assessments import AssessmentRepository
from graphmind.graph.ownership import claim_workspace
from graphmind.graph.queries import EntityFact, GraphQueries
from graphmind.graph.relate import RelateGraph
from graphmind.graph.snapshots import GraphStateError, SnapshotRepository
from graphmind.ingestion.baseline import graph_health
from graphmind.ingestion.changes import apply_change, reset_demo
from graphmind.ingestion.validation import SnapshotValidationError, load_snapshot
from graphmind.models.agent import AgentMode, AgentRequest
from graphmind.models.analysis import AnalysisRequest, AnalysisResult, EntityContextData, ImpactData, TraversalData
from graphmind.models.decisions import CandidatesRequest, ConsolidationData, ConsolidationRequest, RetirementData, RetirementRequest
from graphmind.models.serialization import canonical_json
from graphmind.services.analysis import AnalysisError, AnalysisService
from graphmind.services.decisions import DecisionService
from graphmind.ui.network import MAX_NODES, make_network

PAGES = ("Portfolio", "Graph explorer", "Impact", "Consolidation", "Retirement", "Agent", "Data & history")
EXAMPLES = (
    "Can we replace Legacy SMS Gateway with Notification Service, what breaks and what do we save?",
    "Impact of Customer MDM", "Impact of Customer PostgreSQL", "Can we retire Legacy Customer Reporting?",
    "Find consolidation candidates",
)


@dataclass(frozen=True)
class Workspace:
    store: Path
    manifest: Path
    snapshot: str

    def read(self) -> RelateGraph:
        return RelateGraph(self.store, read_only=True)

    def entities(self) -> tuple[EntityFact, ...]:
        with self.read() as graph:
            return GraphQueries(graph, self.snapshot).entity_catalog()

    def save(self, request, result: AnalysisResult) -> None:
        if result.structured_result is not None:
            with RelateGraph(self.store) as writer:
                AssessmentRepository(writer).save(request.model_dump(mode="json"), json.loads(canonical_json(result)))


def _row_table(rows, *, empty: str = "No matching records.") -> None:
    if rows:
        st.dataframe(rows, hide_index=True, width="stretch")
    else:
        st.caption(empty)


def _record(value) -> dict:
    return json.loads(canonical_json(value))


def _label(fact: EntityFact) -> str:
    return f"{fact.entity.id} · {fact.entity.name}"


def _choose(label: str, facts: tuple[EntityFact, ...], key: str, *, index: int = 0) -> str | None:
    labels = {fact.entity.id: _label(fact) for fact in facts}
    return st.selectbox(label, list(labels), format_func=labels.__getitem__, key=key, index=index if labels else None)


def _active_apps(workspace: Workspace, lifecycle: str | None = None) -> tuple[EntityFact, ...]:
    with workspace.read() as graph:
        facts = GraphQueries(graph, workspace.snapshot).active_applications()
    return tuple(fact for fact in facts if lifecycle is None or fact.evidence.source_record["lifecycle"] == lifecycle)


def _limitations(result) -> None:
    st.caption(f"Snapshot {result.snapshot_id} · Evidence {result.completeness}")
    for item in result.limitations:
        st.warning(f"{item.code} · {item.message}")
    if result.truncated:
        st.warning("Results are limited to the retrieved portion of the graph.")


def _evidence(records, key: str) -> None:
    items = {_record(item)["evidence_id"]: _record(item) for item in records}
    with st.expander("Source evidence"):
        if not items:
            st.caption("No source records were returned.")
            return
        _row_table([
            {"Reference": key, "File": row["source_file"], "Record ID": row["source_record_id"], "Observed UTC": row["observed_at"]}
            for key, row in items.items()
        ])
        selected = st.selectbox("Inspect source record", list(items), key=f"evidence_{key}")
        st.json(items[selected]["source_record"], expanded=False)


def _portfolio(workspace: Workspace) -> None:
    st.header("Portfolio overview")
    with workspace.read() as graph:
        stats = GraphQueries(graph, workspace.snapshot).portfolio()
        counts = SnapshotRepository(graph).counts(workspace.snapshot)
    columns = st.columns(5)
    for col, label, value in zip(columns, (
        "Active applications", "Legacy applications", "Annual run cost", "Active integrations", "Capabilities",
    ), (stats["active_applications"], stats["legacy_applications"], f"${stats['annual_cost_usd']:,}",
        counts.active_integrations, stats["capabilities"]), strict=True):
        col.metric(label, value, border=True)
    if stats["unknown_costs"]:
        st.warning(f"Annual run cost is a known subtotal. {stats['unknown_costs']} active applications have unknown cost.")
    st.subheader("Consolidation candidates")
    _candidate_table(workspace)


def _candidate_table(workspace: Workspace) -> None:
    with workspace.read() as graph:
        service = DecisionService(graph)
        ranking = service.discover_candidates(CandidatesRequest(snapshot_id=workspace.snapshot))
        rows = []
        for pair in ranking.structured_result.candidates:
            result = service.assess_consolidation(ConsolidationRequest(
                source_id=pair.source_id, target_id=pair.target_id, snapshot_id=workspace.snapshot,
            )).structured_result
            financial = result.financial
            rows.append({
                "Source": pair.source_name, "Target": pair.target_name, "Overlap": f"{pair.overlap_percent:.1f}%",
                "Source coverage": f"{pair.coverage_percent:.1f}%", "Decision": result.decision,
                "Net annual savings (USD)": financial.net_annual_savings_usd,
                "Payback (months)": str(financial.payback_months_display) if financial.payback_months_display is not None else "Unavailable",
            })
    _row_table(rows, empty="No ranked pairs for this snapshot.")
    _limitations(ranking)


def _explorer(workspace: Workspace) -> None:
    st.header("Graph explorer")
    st.caption("Dependency arrows show consumer → provider. Resource links point from applications to infrastructure.")
    facts = workspace.entities()
    preferred = st.session_state.pop("focus_entity", None)
    if preferred and any(fact.entity.id == preferred for fact in facts):
        st.session_state["explorer_search"] = ""
        st.session_state["explorer_entity"] = preferred
    query = st.text_input("Find by ID, name, or alias", key="explorer_search")
    if query.strip():
        with workspace.read() as graph:
            match = AnalysisService(graph).resolve_entity(query, workspace.snapshot, ("Application", "Resource"))
        ids = {candidate.id for candidate in match.candidates}
        facts = tuple(fact for fact in facts if fact.entity.id in ids)
        if not facts:
            st.info("No matching entity.")
            return
        if match.truncated:
            st.warning("Search results were truncated.")
    entity_id = _choose("Entity", facts, "explorer_entity")
    if entity_id is None:
        return
    entity = next(fact.entity for fact in facts if fact.entity.id == entity_id)
    direction = st.radio("Dependencies", ("CONSUMERS", "PROVIDERS"), horizontal=True,
                         format_func=lambda value: "Downstream" if value == "CONSUMERS" else "Upstream",
                         disabled=entity.entity_type == "Resource")
    if entity.entity_type == "Resource":
        direction = "CONSUMERS"
    active_filter = st.selectbox("Integration records", ("Active only", "Active and inactive", "Inactive only"), key="integration_filter")
    depth = st.slider("Traversal depth", 1, 8, 2, key="explorer_depth")
    with workspace.read() as graph:
        service = AnalysisService(graph)
        context_result = service.analyze(AnalysisRequest(
            analysis_type="ENTITY_CONTEXT", target_id=entity_id, snapshot_id=workspace.snapshot,
        ), include_inactive=active_filter != "Active only")
        context = context_result.structured_result
        walk_result = None
        if active_filter != "Inactive only" and entity.status == "ACTIVE" and entity.environment == "PROD":
            kind = "IMPACT" if entity.entity_type == "Resource" else "DEPENDENCIES"
            walk_result = service.analyze(AnalysisRequest(
                analysis_type=kind, target_id=entity_id, snapshot_id=workspace.snapshot, max_depth=depth,
            ), direction=direction)
    walk = walk_result.structured_result if walk_result else None
    if isinstance(walk, ImpactData):
        walk = walk.traversal
    paths = [path for item in walk.applications for path in item.paths] if isinstance(walk, TraversalData) else []
    path_index = st.selectbox("Highlight an evidence path", range(len(paths)), index=None,
                              format_func=lambda index: " → ".join(paths[index].node_ids) + " · " + ", ".join(paths[index].link_ids))
    highlight = paths[path_index] if path_index is not None else None
    assert isinstance(context, EntityContextData)
    network = make_network(entity, context, walk, direction, active_filter, highlight)
    if network.truncated:
        st.warning(f"Graph display truncated at {MAX_NODES} nodes or the edge display limit.")
    if active_filter != "Active only":
        st.caption("Inactive integrations appear as dashed direct links. Multi-hop evidence paths use active integrations.")
    if st.toggle("Show graph", value=True):
        st.graphviz_chart(network.dot, width="stretch", alt="Topology for the selected entity")
    with st.expander("Graph tables", expanded=True):
        _row_table(network.nodes)
        _row_table(network.edges)
    with st.expander("Entity details"):
        st.json(_record(context), expanded=False)
    _limitations(walk_result or context_result)
    combined = {item.evidence_id: item for result in (context_result, walk_result) if result for item in result.evidence}
    _evidence(combined.values(), "explorer")


def _impact(workspace: Workspace) -> None:
    st.header("Impact analysis")
    st.caption("Scenario · Hypothetical outage")
    facts = tuple(fact for fact in workspace.entities() if fact.entity.status == "ACTIVE" and fact.entity.environment == "PROD")
    with st.form("impact_form"):
        entity = _choose("Application or resource", facts, "impact_entity")
        depth = st.slider("Traversal depth", 1, 8, 8, key="impact_depth")
        submitted = st.form_submit_button("Analyze impact", type="primary")
    if submitted and entity:
        request = AnalysisRequest(analysis_type="IMPACT", target_id=entity, max_depth=depth, snapshot_id=workspace.snapshot)
        with workspace.read() as graph:
            result = AnalysisService(graph).analyze(request)
        workspace.save(request, result)
        st.session_state["impact_result"] = result
    result = st.session_state.get("impact_result")
    if result and result.snapshot_id == workspace.snapshot:
        impact = result.structured_result
        walk = impact.traversal
        st.subheader(f"Root · {result.resolved_entities[0].name} ({result.resolved_entities[0].id})")
        for col, (title, value) in zip(st.columns(4), (
            ("Required", len(walk.required_ids)), ("Potential only", len(walk.potential_only_ids)),
            ("Direct", len(walk.direct_ids)), ("Transitive", len(walk.transitive_ids)),
        ), strict=True):
            col.metric(title, value, border=True)
        _limitations(result)
        if walk.cycle_detected:
            st.warning("A dependency cycle was detected.")
        _row_table([{"Application": item.application.name, "ID": item.application.id, "Classification": item.classification,
                     "Hops": item.minimum_hops, "Criticality": item.application.criticality} for item in walk.applications])
        st.write("**Criticality counts**", impact.criticality_counts)
        for title, rows in (("Processes and steps", impact.processes), ("Owners", impact.owners), ("Scoped controls", impact.controls)):
            with st.expander(title):
                st.json(_record(rows), expanded=False)
        with st.expander("Dependency evidence paths"):
            st.caption(walk.direction_legend)
            _row_table([{"Application": item.application.id, "Path": " → ".join(path.node_ids),
                         "Link IDs": ", ".join(path.link_ids), "Required": path.required,
                         "Evidence": ", ".join(path.evidence_ids)} for item in walk.applications for path in item.paths])
        _evidence(result.evidence, "impact")


def _findings(result, statuses: set[str]) -> None:
    _row_table([{"Rule": item.rule_id, "Severity": item.severity, "Finding": item.message,
                 "Evidence": ", ".join(item.evidence_ids)} for item in result.findings if item.status in statuses])


def _consolidation(workspace: Workspace) -> None:
    st.header("Consolidation")
    with st.expander("Candidate ranking", expanded=True):
        _candidate_table(workspace)
    with st.form("consolidation_form"):
        col1, col2 = st.columns(2)
        with col1:
            source = _choose("Legacy source", _active_apps(workspace, "LEGACY"), "consolidation_source")
        with col2:
            target = _choose("Strategic target", _active_apps(workspace, "STRATEGIC"), "consolidation_target")
        submitted = st.form_submit_button("Assess consolidation", type="primary")
    if submitted and source and target:
        request = ConsolidationRequest(source_id=source, target_id=target, snapshot_id=workspace.snapshot)
        with workspace.read() as graph:
            result = DecisionService(graph).assess_consolidation(request)
        workspace.save(request, result)
        st.session_state["consolidation_result"] = result
    result = st.session_state.get("consolidation_result")
    if result and result.snapshot_id == workspace.snapshot:
        data: ConsolidationData = result.structured_result
        st.subheader(f"{data.source_id} → {data.target_id} · {data.decision}")
        _limitations(result)
        st.write("**Hard blockers**")
        _findings(result, {"HARD_BLOCKER"})
        st.write("**Evidence gaps, migration requirements and advisories**")
        _findings(result, {"UNKNOWN", "MIGRATION_REQUIRED", "ADVISORY"})
        with st.expander("Capabilities, scoped controls and migration obligations", expanded=True):
            st.json(_record({"Capabilities": data.capabilities, "Controls": data.scoped_controls,
                             "Technical fit": data.technical_fit, "Data disposition": data.data_disposition,
                             "Required integrations": data.required_inbound_integration_ids,
                             "Required process steps": data.required_process_step_ids}), expanded=False)
        with st.expander("Financial estimate and assumptions", expanded=True):
            st.json(_record(data.financial), expanded=True)
        _plan(data.migration_plan)
        _evidence(result.evidence, "consolidation")


def _plan(actions) -> None:
    st.subheader("Migration checklist")
    _row_table([{"Order": action.order, "Action": action.description, "Team": action.responsible_team,
                 "Status": action.status, "Evidence": ", ".join(action.evidence_ids)} for action in actions])
    st.info("Human architecture, risk, and business approval is required before external retirement.")


def _retirement(workspace: Workspace) -> None:
    st.header("Retirement assessment")
    with st.form("retirement_form"):
        entity = _choose("Application", _active_apps(workspace), "retirement_entity")
        submitted = st.form_submit_button("Assess retirement", type="primary")
    if submitted and entity:
        request = RetirementRequest(application_id=entity, snapshot_id=workspace.snapshot)
        with workspace.read() as graph:
            result = DecisionService(graph).assess_retirement(request)
        workspace.save(request, result)
        st.session_state["retirement_result"] = result
    result = st.session_state.get("retirement_result")
    if result and result.snapshot_id == workspace.snapshot:
        data: RetirementData = result.structured_result
        st.subheader(f"{data.application_id} · {data.decision}")
        _limitations(result)
        for title, statuses in (("Hard blockers", {"HARD_BLOCKER"}), ("Missing evidence", {"UNKNOWN"}),
                                ("Advisories and resource inventory", {"ADVISORY", "INVENTORY"})):
            st.write(f"**{title}**")
            _findings(result, statuses)
        _plan(data.migration_plan)
        _evidence(result.evidence, "retirement")


def _agent(workspace: Workspace, mode: str) -> None:
    st.header("Agent workspace")
    example = st.selectbox("Example question", EXAMPLES)
    question = example if st.button("Run example") else st.chat_input("Ask about impact, dependencies, consolidation, or retirement")
    previous = st.session_state.get("agent_turn")
    resume_id = None
    if previous and previous.clarification and previous.clarification.can_resume:
        with st.form("clarification_form"):
            choices = {item.id: f"{item.id} · {item.name}" for item in previous.clarification.candidates}
            reply = st.selectbox("Select an entity", choices, format_func=choices.__getitem__) if choices else st.text_input("Provide a known entity ID or name")
            if st.form_submit_button("Send clarification") and reply:
                question, resume_id = reply, previous.assessment_id
    if question:
        provider, error = None, None
        if mode == "LLM" and resume_id is None:
            try:
                provider = ChatProvider.from_environment()
            except ProviderError as exc:
                error = exc.code
        turn = AgentApplication(workspace.store, provider, error).ask(AgentRequest(
            question=question, mode=mode, snapshot_id=workspace.snapshot if resume_id is None else None, resume_id=resume_id,
        ))
        st.session_state["agent_turn"] = turn
        st.session_state["agent_question"] = question if not turn.error or turn.error.code != "REQUEST_REJECTED" else "Request rejected"
        if turn.clarification and turn.clarification.can_resume:
            st.rerun()
    turn = st.session_state.get("agent_turn")
    if turn:
        with st.chat_message("user"):
            st.text(st.session_state["agent_question"])
        with st.chat_message("assistant"):
            st.caption(f"{turn.execution_mode} · {turn.execution_status} · {turn.snapshot_id}")
            st.text(turn.explanation.text)
            _limitations(turn)
            _row_table([{"Entity": item.name, "ID": item.id, "Evidence": item.evidence_id} for item in turn.resolved_entities], empty="No resolved entities yet.")
            if turn.snapshot_id == workspace.snapshot and turn.resolved_entities:
                selected = st.selectbox("Resolved entity", [item.id for item in turn.resolved_entities])
                if st.button("Open in graph explorer"):
                    st.session_state.update(navigate="Graph explorer", focus_entity=selected)
                    st.rerun()
            with st.expander("Plan and tool trace"):
                if turn.plan:
                    st.json(turn.plan.model_dump(mode="json"), expanded=False)
                _row_table([{"Tool": entry.tool, "Parameters": canonical_json(entry.parameters), "Status": entry.status,
                             "Rows": entry.row_count, "Elapsed (ms)": entry.elapsed_ms,
                             "Error": entry.response.error.code if entry.response.error else None} for entry in turn.tool_trace])
            if turn.structured_result:
                with st.expander("Structured result"):
                    st.json(turn.structured_result, expanded=False)
            _evidence(turn.evidence, "agent")


def _data(workspace: Workspace, current: str, snapshots: list[dict]) -> None:
    st.header("Data & assessment history")
    data, history = st.tabs(("Snapshots and changes", "Saved assessments"))
    with data:
        st.write(f"**Current snapshot** · {current}")
        _row_table(snapshots)
        changed = max((row for row in snapshots if row["change_id"]), key=lambda row: row["published_at"], default=None)
        if changed:
            st.caption(f"Latest change · {changed['change_id']} · {changed['snapshot_id']}")
            st.caption(changed["coverage_assumption"])
        with workspace.read() as graph:
            meta = SnapshotRepository(graph).properties(workspace.snapshot)
        with st.expander("Snapshot manifest and counts"):
            st.json(json.loads(meta.get("source_manifest_json", meta["record_json"])), expanded=False)
            st.json(asdict(graph_health(workspace.store, workspace.snapshot).counts), expanded=True)
            try:
                validated = load_snapshot(workspace.manifest)
                st.success(f"Baseline source validation passed for {sum(validated.source_counts.values())} records.")
            except SnapshotValidationError as error:
                st.error(f"{error.code} · {error}")
        fixture_root = workspace.manifest.parent.parent / "tests" / "fixtures"
        fixtures = {"CH001 · SMS integration remap": "integration_change.json", "CH_BAD · Invalid provider": "invalid_change.json"}
        with st.form(f"change_form_{current}"):
            change = st.selectbox("Demo change batch", list(fixtures), key="demo_change")
            confirm = st.checkbox("I confirm this local change batch", key=f"confirm_change_{current}")
            submitted = st.form_submit_button("Apply change batch")
        if submitted:
            if confirm:
                try:
                    result = apply_change(workspace.store, fixture_root / fixtures[change])
                except (GraphStateError, SnapshotValidationError) as error:
                    st.error(f"{error.code} · {error}")
                else:
                    st.session_state["flash"] = f"{result.change_id} · {result.status} · {result.snapshot.snapshot_id}"
                    st.rerun()
            else:
                st.error("CONFIRMATION_REQUIRED · Confirm the change batch first.")
        with st.form(f"reset_form_{current}"):
            confirmed = st.checkbox("I confirm selection of the original baseline", key=f"confirm_reset_{current}")
            reset = st.form_submit_button("Select baseline")
        if reset:
            if confirmed:
                snapshot = reset_demo(workspace.store, confirmed=True)
                st.session_state["flash"] = f"Selected baseline {snapshot.snapshot_id}. Assessment history is available."
                st.rerun()
            else:
                st.error("CONFIRMATION_REQUIRED · Confirm selection of the baseline first.")
        if changed:
            _compare_snapshots(workspace, changed)
    with history:
        with workspace.read() as graph:
            history_repo = AssessmentRepository(graph)
            rows = history_repo.list()
            _row_table(rows, empty="No saved assessments yet.")
            if rows:
                chosen = st.selectbox("Open saved assessment", [row["assessment_id"] for row in rows])
                entry = history_repo.get(chosen)
                st.caption(f"Original snapshot · {entry.snapshot_id} · Rule version {entry.rule_version}")
                st.json(entry.result, expanded=False)
                _evidence(entry.result.get("evidence", ()), "history")


def _compare_snapshots(workspace: Workspace, changed: dict) -> None:
    with st.expander("Compare impact around the latest change"):
        entity_id = _choose("Application to compare", _active_apps(workspace), "comparison_app")
        if entity_id and st.button("Compare snapshots"):
            rows = []
            with workspace.read() as graph:
                service = AnalysisService(graph)
                for snapshot in (changed["parent_snapshot_id"], changed["snapshot_id"]):
                    result = service.analyze(AnalysisRequest(analysis_type="IMPACT", target_id=entity_id, snapshot_id=snapshot))
                    if result.structured_result:
                        walk = result.structured_result.traversal
                        rows.append({"Snapshot": snapshot, "Required": len(walk.required_ids), "Direct": ", ".join(walk.direct_ids),
                                     "Required IDs": ", ".join(walk.required_ids), "Evidence": result.completeness})
            _row_table(rows)


def main() -> None:
    st.set_page_config(page_title="GraphMind", page_icon="◈", layout="wide")
    parser = argparse.ArgumentParser(add_help=False)
    parser.add_argument("--store", type=Path, default=os.getenv("GRAPHMIND_UI_STORE", "storage/graphmind"))
    parser.add_argument("--manifest", type=Path, default=os.getenv("GRAPHMIND_UI_MANIFEST", "data/manifest.json"))
    parser.add_argument("--mode", choices=("OFFLINE", "LLM"), default="OFFLINE")
    args, _ = parser.parse_known_args()
    try:
        store = args.store.resolve()
        if not store.exists():
            st.error("Relate store unavailable. Run graphmind ingest before starting the workspace.")
            return
        with claim_workspace(store):
            _show(store, args.manifest.resolve(), args.mode)
    except (GraphStateError, SnapshotValidationError, AnalysisError) as error:
        st.error(f"{error.code} · {error}")
    except ValidationError as error:
        st.error("INVALID_PARAMETERS · Check the analysis inputs.")
        st.json(error.errors(include_input=False, include_context=False, include_url=False), expanded=False)
    except (relate.Error, OSError):
        st.error("GRAPH_UNAVAILABLE · The local Relate operation could not complete.")


def _show(store: Path, manifest: Path, initial_mode: AgentMode) -> None:
    with RelateGraph(store, read_only=True) as graph:
        repository = SnapshotRepository(graph)
        current = repository.select().snapshot_id
        snapshots = repository.list()
    st.title("GraphMind")
    st.caption("Synthetic metadata · Acme Financial Services")
    st.sidebar.caption(f"Relate {RelateGraph.version} · Current {current}")
    if target := st.session_state.pop("navigate", None):
        st.session_state["workspace_page"] = target
    page = st.sidebar.radio("Workspace", PAGES, key="workspace_page")
    ids = [current, *(row["snapshot_id"] for row in snapshots if row["snapshot_id"] != current)]
    selected = st.sidebar.selectbox("Snapshot", ["Current snapshot", *ids])
    modes = ("OFFLINE", "LLM")
    mode = st.sidebar.radio("Agent mode", modes, index=modes.index(initial_mode), horizontal=True, key="agent_mode")
    st.sidebar.caption("Offline mode uses deterministic planning and explanations.")
    if flash := st.session_state.pop("flash", None):
        st.success(flash)
    workspace = Workspace(store, manifest, current if selected == "Current snapshot" else selected)
    if page == "Data & history":
        _data(workspace, current, snapshots)
    elif page == "Agent":
        _agent(workspace, mode)
    else:
        {"Portfolio": _portfolio, "Graph explorer": _explorer, "Impact": _impact,
         "Consolidation": _consolidation, "Retirement": _retirement}[page](workspace)


if __name__ == "__main__":
    main()
