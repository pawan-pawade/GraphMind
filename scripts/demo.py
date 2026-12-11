"""Run the GraphMind acceptance scenarios in an isolated Relate store."""

import argparse
import json
import subprocess
import sys
from pathlib import Path
from tempfile import mkdtemp


ROOT = Path(__file__).resolve().parents[1]
FIXTURES = ROOT / "tests" / "fixtures"
SMS_QUESTION = "Can we replace Legacy SMS Gateway with Notification Service, what breaks and what do we save?"


def cli(*args: str, expected_error: str | None = None) -> dict:
    result = subprocess.run(
        [sys.executable, "-m", "graphmind.cli", *args],
        cwd=ROOT, capture_output=True, text=True, check=False,
    )
    if expected_error:
        if result.returncode != 0 and json.loads(result.stderr)["error"]["code"] == expected_error:
            return {}
        raise SystemExit(f"{' '.join(args)} did not report {expected_error}.")
    if result.returncode != 0:
        raise SystemExit(result.stderr.strip() or f"{args[0]} exited {result.returncode}")
    return json.loads(result.stdout)


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--store", type=Path, help="New store directory. Defaults to a unique directory under storage/.")
    parser.add_argument("--mode", choices=("OFFLINE", "LLM"), default="OFFLINE")
    args = parser.parse_args()
    if args.store:
        store = args.store.resolve()
        store.mkdir(parents=True, exist_ok=False)
    else:
        parent = ROOT / "storage"
        parent.mkdir(exist_ok=True)
        store = Path(mkdtemp(prefix="demo-", dir=parent))
    print(f"Synthetic demo store: {store}", flush=True)

    def run(*command: str, expected_error: str | None = None) -> dict:
        return cli(*command, "--store", str(store), expected_error=expected_error)

    source = cli("validate")
    run("ingest")
    baseline = run("health")
    baseline_id = baseline["current_snapshot_id"]
    print(f'{baseline["backend"]} {baseline["version"]} · {baseline_id} · {source["source_record_count"]} source records')
    print("Baseline counts:", baseline["counts"])

    for entity_id in ("A05", "R01", "A11"):
        traversal = run("impact", entity_id)["structured_result"]["traversal"]
        print(f'{entity_id} impact: {len(traversal["required_ids"])} required · {len(traversal["potential_only_ids"])} potential')
    candidates = run("candidates")["structured_result"]["candidates"]
    print("Ranked pairs:", ", ".join(f'{pair["source_id"]}→{pair["target_id"]}' for pair in candidates))
    for source_id, target_id in (("A03", "A04"), ("A12", "A11"), ("A18", "A19")):
        decision = run("consolidate", source_id, target_id)["structured_result"]
        financial = decision["financial"]
        retirement = run("retire-assessment", source_id)["structured_result"]["decision"]
        print(f'{source_id}→{target_id}: {decision["decision"]} · '
              f'net annual savings USD {financial["net_annual_savings_usd"]:,} · retirement {retirement}')

    turn = run("ask", SMS_QUESTION, "--mode", args.mode)
    tools = " → ".join(step["tool"] for step in turn["tool_trace"])
    print(f'Agent: {turn["execution_mode"]} · {turn["execution_status"]} · {tools}')
    if turn["execution_mode"] != args.mode or not turn["persisted"]:
        limits = ", ".join(item["code"] for item in turn["limitations"])
        raise SystemExit(f"Requested {args.mode} assessment did not complete and persist in that mode. {limits}")

    run("apply-change", str(FIXTURES / "invalid_change.json"), expected_error="DANGLING_REFERENCE")
    if run("health") != baseline:
        raise SystemExit("Rejected CH_BAD changed baseline health.")
    print("CH_BAD rejected. Current snapshot and business counts preserved.")

    update = run("apply-change", str(FIXTURES / "integration_change.json"))
    changed = run("health")
    historical = run("health", "--snapshot", baseline_id)
    before = run("impact", "A12", "--snapshot", baseline_id)["structured_result"]["traversal"]["required_ids"]
    after = run("impact", "A12")["structured_result"]["traversal"]["required_ids"]
    retirement = run("retire-assessment", "A12")["structured_result"]["decision"]
    print(f'{update["change_id"]} · {changed["current_snapshot_id"]} · {changed["counts"]}')
    print(f"A12 required impact: {len(before)} → {len(after)} · "
          f'removed {", ".join(sorted(set(before) - set(after)))} · retirement {retirement}')
    saved = run("assessment", turn["assessment_id"])
    if historical["counts"] != baseline["counts"] or saved["result"] != turn:
        raise SystemExit("Historical baseline counts or saved assessment changed.")
    print(f'Reopened {saved["assessment_id"]} · {saved["snapshot_id"]} · rules {saved["rule_version"]}')


if __name__ == "__main__":
    main()
