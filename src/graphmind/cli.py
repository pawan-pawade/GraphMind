"""Validate sources, inspect the graph, and assess application decisions."""

import argparse
import json
import sys
from dataclasses import asdict
from decimal import Decimal
from pathlib import Path

import relate
from pydantic import ValidationError

from graphmind.graph.relate import RelateGraph
from graphmind.graph.snapshots import GraphStateError
from graphmind.ingestion.baseline import graph_health, ingest_baseline
from graphmind.ingestion.validation import SnapshotValidationError, load_snapshot
from graphmind.models.analysis import AnalysisRequest
from graphmind.models.decisions import CandidatesRequest, ConsolidationRequest, RetirementRequest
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
    for command in (resolve, context, dependencies, impact):
        command.add_argument("entity", help="Entity ID, name, or alias")
    for command in (resolve, context, dependencies, impact, candidates, consolidate, retirement):
        command.add_argument("--store", default=DEFAULT_STORE, type=Path)
        command.add_argument("--snapshot", help="Select a snapshot ID. Defaults to the current snapshot.")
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


def _analysis_report(args: argparse.Namespace) -> dict[str, object]:
    try:
        path = args.store.resolve()
    except (OSError, RuntimeError, ValueError) as error:
        raise GraphStateError("INVALID_STORE_PATH", str(error)) from error

    with RelateGraph(path, read_only=True) as graph:
        if args.command in DECISION_COMMANDS:
            return _decision_report(graph, args)
        service = AnalysisService(graph)
        if args.command == "resolve":
            allowed = ENTITY_TYPES if args.type == "all" else (args.type.capitalize(),)
            return asdict(service.resolve_entity(args.entity, args.snapshot, allowed))
        request = AnalysisRequest(
            analysis_type=ANALYSIS_COMMANDS[args.command], target_id=args.entity,
            snapshot_id=args.snapshot, max_depth=getattr(args, "depth", 8),
        )
        return asdict(service.analyze(
            request, direction=getattr(args, "direction", "PROVIDERS"),
            include_inactive=getattr(args, "include_inactive", False),
        ))


def _decision_report(graph: RelateGraph, args: argparse.Namespace) -> dict[str, object]:
    service = DecisionService(graph)
    if args.command == "candidates":
        return asdict(service.discover_candidates(CandidatesRequest(source_id=args.source, snapshot_id=args.snapshot)))
    if args.command == "consolidate":
        request = ConsolidationRequest(
            source_id=args.source, target_id=args.target, snapshot_id=args.snapshot, max_depth=args.depth,
        )
        return asdict(service.assess_consolidation(request))
    return asdict(service.assess_retirement(RetirementRequest(
        application_id=args.entity, snapshot_id=args.snapshot, max_depth=args.depth,
    )))


def _encode_json(value: object) -> str:
    if isinstance(value, Decimal):
        return format(value, "f")
    raise TypeError(f"Cannot serialize {type(value).__name__} to JSON")


def main(argv: list[str] | None = None) -> int:
    args = _parser().parse_args(argv)
    try:
        if args.command == "validate":
            result = _validation_report(args.manifest)
        elif args.command == "ingest":
            result = asdict(ingest_baseline(args.manifest, args.store))
        elif args.command == "health":
            result = asdict(graph_health(args.store, args.snapshot))
        else:
            result = _analysis_report(args)
    except SnapshotValidationError as error:
        details = {"code": error.code, "file": error.file, "record": error.record, "message": error.message}
    except (GraphStateError, AnalysisError) as error:
        details = {"code": error.code, "message": str(error), "retryable": False}
    except ValidationError as error:
        details = {"code": "INVALID_PARAMETERS", "message": str(error), "retryable": False}
    except relate.Error as error:
        code = "TIMEOUT" if error.neo4j_code == "Neo.ClientError.Transaction.TransactionTimedOutClientConfiguration" else "RELATE_ERROR"
        details = {
            "code": code, "message": str(error),
            "backend_code": error.neo4j_code, "retryable": error.retryable,
        }
    except OSError as error:
        details = {"code": "STORE_ERROR", "message": str(error)}
    else:
        print(json.dumps(result, indent=2, sort_keys=True, default=_encode_json, allow_nan=False))
        return 0

    print(json.dumps({"error": details}, sort_keys=True), file=sys.stderr)
    return 1


if __name__ == "__main__":
    raise SystemExit(main())
