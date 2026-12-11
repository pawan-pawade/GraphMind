"""Validate sources, inspect the graph, and assess application decisions."""

import argparse
import json
import sys
from contextlib import nullcontext
from dataclasses import asdict
from pathlib import Path

import relate
from pydantic import ValidationError

from graphmind.agent.orchestrator import AgentApplication
from graphmind.agent.provider import ChatProvider, ProviderError
from graphmind.graph.assessments import AssessmentRepository
from graphmind.graph.ownership import StoreOwner, claim_workspace
from graphmind.graph.relate import RelateGraph
from graphmind.graph.snapshots import GraphStateError
from graphmind.ingestion.baseline import graph_health, ingest_baseline
from graphmind.ingestion.changes import apply_change, reset_demo
from graphmind.ingestion.validation import SnapshotValidationError, load_snapshot
from graphmind.models.agent import AgentRequest
from graphmind.models.analysis import AnalysisRequest
from graphmind.models.decisions import CandidatesRequest, ConsolidationRequest, RetirementRequest
from graphmind.models.serialization import canonical_json, json_default
from graphmind.services.analysis import ENTITY_TYPES, AnalysisError, AnalysisService
from graphmind.services.decisions import DecisionService

DEFAULT_MANIFEST = Path("data/manifest.json")
DEFAULT_STORE = Path("storage/graphmind")
ANALYSIS_COMMANDS = {"context": "ENTITY_CONTEXT", "dependencies": "DEPENDENCIES", "impact": "IMPACT"}
DECISION_COMMANDS = {"candidates", "consolidate", "retire-assessment"}


def _parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(prog="graphmind", description=__doc__)
    commands = parser.add_subparsers(dest="command", required=True)

    validate = commands.add_parser("validate", help="Validate the complete source snapshot")
    validate.add_argument("--manifest", default=DEFAULT_MANIFEST, type=Path)

    ingest = commands.add_parser("ingest", help="Publish the baseline into Relate")
    ingest.add_argument("--manifest", default=DEFAULT_MANIFEST, type=Path)
    ingest.add_argument("--store", default=DEFAULT_STORE, type=Path)

    health = commands.add_parser("health", help="Open the persisted graph read-only and report its counts")
    health.add_argument("--store", default=DEFAULT_STORE, type=Path)
    health.add_argument("--snapshot", help="Select a snapshot ID. Defaults to the current snapshot.")

    resolve = commands.add_parser("resolve", help="Resolve an entity by ID, name, or alias")
    context = commands.add_parser("context", help="Show entity details and source evidence")
    dependencies = commands.add_parser("dependencies", help="Trace current application dependencies")
    impact = commands.add_parser("impact", help="Analyze a hypothetical application or resource outage")
    candidates = commands.add_parser("candidates", help="Rank legacy-to-strategic consolidation candidates")
    consolidate = commands.add_parser("consolidate", help="Assess a directional consolidation pair")
    retirement = commands.add_parser("retire-assessment", help="Assess retirement without assuming migration")
    ask = commands.add_parser("ask", help="Run a bounded natural-language analysis")
    history = commands.add_parser("history", help="List saved assessment summaries")
    assessment = commands.add_parser("assessment", help="Retrieve an immutable saved assessment")
    change = commands.add_parser("apply-change", help="Validate and publish a local integration change")
    reset = commands.add_parser("reset-demo", help="Select the original baseline snapshot")
    ui = commands.add_parser("ui", help="Launch the local Streamlit workspace")
    for command in (resolve, context, dependencies, impact):
        command.add_argument("entity", help="Entity ID, name, or alias")
    for command in (resolve, context, dependencies, impact, candidates, consolidate, retirement, ask, history, assessment, change, reset, ui):
        command.add_argument("--store", default=DEFAULT_STORE, type=Path)
    for command in (resolve, context, dependencies, impact, candidates, consolidate, retirement, ask):
        command.add_argument("--snapshot", help="Select a snapshot ID. Defaults to the current snapshot.")
    for command in (context, dependencies, impact, candidates, consolidate, retirement):
        command.add_argument("--save", action="store_true", help="Save the structured assessment in local history")
    ask.add_argument("question", help="Question or a reply to an entity clarification")
    ask.add_argument("--mode", type=str.upper, choices=("OFFLINE", "LLM"), default="OFFLINE")
    ask.add_argument("--resume", help="Assessment ID of the clarification to answer")
    history.add_argument("--snapshot", help="Filter by snapshot ID. Defaults to all snapshots.")
    history.add_argument("--limit", type=int, default=20, help="Number of entries from 1 to 100")
    assessment.add_argument("assessment_id")
    change.add_argument("file", type=Path, help="Local change batch JSON file")
    reset.add_argument("--confirm", action="store_true", help="Confirm selection of the baseline")
    ui.add_argument("--manifest", default=DEFAULT_MANIFEST, type=Path)
    ui.add_argument("--port", default=8501, type=int)
    ui.add_argument("--mode", type=str.upper, choices=("OFFLINE", "LLM"), default="OFFLINE", help="Initial agent mode")
    ui.add_argument("--init", action="store_true", help="Load the baseline if the store is missing or empty")
    resolve.add_argument("--type", choices=("application", "resource", "all"), default="application")
    context.add_argument("--include-inactive", action="store_true", help="Include historical integration records")
    dependencies.add_argument("--direction", type=str.upper, choices=("PROVIDERS", "CONSUMERS"), default="PROVIDERS")
    candidates.add_argument("--source", help="Restrict the ranking to one legacy application")
    consolidate.add_argument("source", help="Legacy source ID, name, or alias")
    consolidate.add_argument("target", help="Strategic target ID, name, or alias")
    retirement.add_argument("entity", help="Application ID, name, or alias")
    for command in (dependencies, impact, consolidate, retirement):
        command.add_argument("--depth", type=int, default=8, help="Maximum traversal depth from 1 to 8")
    return parser


def _validation_report(path: Path) -> dict[str, object]:
    snapshot = load_snapshot(path)
    counts = snapshot.source_counts
    return {
        "snapshot_id": snapshot.manifest.snapshot_id,
        "dataset_id": snapshot.manifest.dataset_id,
        "source_file_count": len(counts),
        "source_record_count": sum(counts.values()),
        "counts_by_source": counts,
    }


def _store_path(args: argparse.Namespace) -> Path:
    try:
        return args.store.resolve()
    except (OSError, RuntimeError, ValueError) as error:
        raise GraphStateError("INVALID_STORE_PATH", str(error)) from error


def _analysis_report(args: argparse.Namespace) -> dict[str, object]:
    path = _store_path(args)
    with RelateGraph(path, read_only=True) as graph:
        if args.command in DECISION_COMMANDS:
            request, result = _decision_report(graph, args)
            inputs = request.model_dump(mode="json")
        else:
            service = AnalysisService(graph)
            if args.command == "resolve":
                allowed = ENTITY_TYPES if args.type == "all" else (args.type.capitalize(),)
                return asdict(service.resolve_entity(args.entity, args.snapshot, allowed))
            request = AnalysisRequest(
                analysis_type=ANALYSIS_COMMANDS[args.command], target_id=args.entity,
                snapshot_id=args.snapshot, max_depth=getattr(args, "depth", 8),
            )
            direction = getattr(args, "direction", "PROVIDERS")
            history_requested = getattr(args, "include_inactive", False)
            result = service.analyze(request, direction=direction, include_inactive=history_requested)
            inputs = {**request.model_dump(mode="json"), "direction": direction, "include_inactive": history_requested}
    payload = json.loads(canonical_json(result))
    if args.save and result.structured_result is not None:
        with RelateGraph(path) as writer:
            AssessmentRepository(writer).save(inputs, payload)
    return payload


def _decision_report(graph: RelateGraph, args: argparse.Namespace):
    service = DecisionService(graph)
    if args.command == "candidates":
        request = CandidatesRequest(source_id=args.source, snapshot_id=args.snapshot)
        return request, service.discover_candidates(request)
    if args.command == "consolidate":
        request = ConsolidationRequest(
            source_id=args.source, target_id=args.target, snapshot_id=args.snapshot, max_depth=args.depth,
        )
        return request, service.assess_consolidation(request)
    request = RetirementRequest(
        application_id=args.entity, snapshot_id=args.snapshot, max_depth=args.depth,
    )
    return request, service.assess_retirement(request)


def _ask_report(args: argparse.Namespace) -> dict[str, object]:
    provider = None
    config_error = None
    if args.mode == "LLM" and not args.resume:
        try:
            provider = ChatProvider.from_environment()
        except ProviderError as error:
            config_error = error.code
    request = AgentRequest(question=args.question, snapshot_id=args.snapshot, mode=args.mode, resume_id=args.resume)
    return AgentApplication(_store_path(args), provider, config_error).ask(request).model_dump(mode="json")


def _history_report(args: argparse.Namespace) -> dict[str, object]:
    with RelateGraph(_store_path(args), read_only=True) as graph:
        repository = AssessmentRepository(graph)
        if args.command == "history":
            return {"assessments": repository.list(args.snapshot, args.limit)}
        return asdict(repository.get(args.assessment_id))


def main(argv: list[str] | None = None) -> int:
    args = _parser().parse_args(argv)
    try:
        if args.command == "ui":
            return _launch_workspace(args)
        writers = {"ingest", "ask", "apply-change", "reset-demo"}
        lease = StoreOwner(_store_path(args)) if args.command in writers or getattr(args, "save", False) else nullcontext()
        with lease:
            result = _run_command(args)
    except SnapshotValidationError as error:
        details = {"code": error.code, "file": error.file, "record": error.record, "message": error.message}
    except (GraphStateError, AnalysisError) as error:
        details = {"code": error.code, "message": str(error), "retryable": False}
    except ValidationError as error:
        issues = error.errors(include_input=False, include_context=False, include_url=False)
        details = {"code": "INVALID_PARAMETERS", "message": "Invalid command arguments.", "issues": issues, "retryable": False}
    except relate.Error as error:
        code = "TIMEOUT" if error.neo4j_code == "Neo.ClientError.Transaction.TransactionTimedOutClientConfiguration" else "RELATE_ERROR"
        details = {
            "code": code, "message": str(error),
            "backend_code": error.neo4j_code, "retryable": error.retryable,
        }
    except OSError as error:
        details = {"code": "STORE_ERROR", "message": str(error)}
    else:
        print(json.dumps(result, indent=2, sort_keys=True, default=json_default, allow_nan=False))
        return 0

    print(json.dumps({"error": details}, sort_keys=True), file=sys.stderr)
    return 1


def _launch_workspace(args: argparse.Namespace) -> int:
    from streamlit.web.cli import main as streamlit_main

    store = _store_path(args)
    claim_workspace(store)
    if args.init and (not store.exists() or (store.is_dir() and not any(store.iterdir()))):
        ingest_baseline(args.manifest, store)
    app = Path(__file__).with_name("ui") / "app.py"
    streamlit_main(args=[
        "run", str(app), "--server.address", "127.0.0.1", "--server.headless", "true",
        "--browser.gatherUsageStats", "false", "--server.port", str(args.port),
        "--", "--store", str(store), "--manifest", str(args.manifest.resolve()), "--mode", args.mode,
    ], prog_name="streamlit", standalone_mode=False)
    return 0


def _run_command(args: argparse.Namespace) -> dict:
    if args.command == "validate":
        return _validation_report(args.manifest)
    if args.command == "ingest":
        return asdict(ingest_baseline(args.manifest, args.store))
    if args.command == "health":
        return asdict(graph_health(args.store, args.snapshot))
    if args.command == "ask":
        return _ask_report(args)
    if args.command in {"history", "assessment"}:
        return _history_report(args)
    if args.command == "apply-change":
        return asdict(apply_change(args.store, args.file))
    if args.command == "reset-demo":
        return {"snapshot": asdict(reset_demo(args.store, confirmed=args.confirm))}
    return _analysis_report(args)


if __name__ == "__main__":
    raise SystemExit(main())
