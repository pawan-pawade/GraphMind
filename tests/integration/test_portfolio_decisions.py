import hashlib
import json
import shutil
import subprocess
import sys
from contextlib import contextmanager
from dataclasses import asdict
from decimal import Decimal
from pathlib import Path

import pytest

from graphmind.graph.relate import RelateGraph
from graphmind.ingestion.baseline import ingest_baseline
from graphmind.models.decisions import CandidateDiscovery, CandidatesRequest, ConsolidationData, ConsolidationRequest, RetirementData, RetirementRequest
from graphmind.services.analysis import AnalysisError
from graphmind.services.decisions import DecisionService
from graphmind.services.rules import RULES

ROOT = Path(__file__).resolve().parents[2]
GOLDEN = json.loads((ROOT / "tests/fixtures/expected_decisions.json").read_bytes(), parse_float=Decimal)


@pytest.fixture(scope="module")
def baseline_store(tmp_path_factory: pytest.TempPathFactory) -> Path:
    path = tmp_path_factory.mktemp("phase3") / "baseline"
    ingest_baseline(ROOT / "data/manifest.json", path)
    return path


@pytest.fixture()
def service(baseline_store: Path):
    with RelateGraph(baseline_store, read_only=True) as graph:
        yield DecisionService(graph)


def _consolidate(service: DecisionService, source: str = "A12", target: str = "A11", depth: int = 8):
    result = service.assess_consolidation(ConsolidationRequest(source_id=source, target_id=target, max_depth=depth))
    assert isinstance(result.structured_result, ConsolidationData)
    return result, result.structured_result


def _retire(service: DecisionService, source: str, depth: int = 8):
    result = service.assess_retirement(RetirementRequest(application_id=source, max_depth=depth))
    assert isinstance(result.structured_result, RetirementData)
    return result, result.structured_result


def _assert_evidence(result, data) -> None:
    known = {item.evidence_id for item in result.evidence}
    assert result.rule_version == "1.0"
    assert result.snapshot_id == GOLDEN["snapshot_id"]
    for item in result.findings:
        assert item.rule_id in RULES
        assert item.evidence_ids and set(item.evidence_ids) <= known
        for check in item.checks:
            assert set(check.coverage_evidence_ids) <= known
    plan = data.migration_plan
    assert [action.order for action in plan] == list(range(1, len(plan) + 1))
    assert [action.stage for action in plan] == sorted(action.stage for action in plan)
    assert {action.stage for action in plan} >= {1, 2, 4, 5, 6, 7}
    assert {action.status for action in plan if action.stage >= 6} == {"REQUIRES_APPROVAL"}
    assert all(action.evidence_ids and set(action.evidence_ids) <= known for action in plan)
    assert data.human_approval_required and not data.execution_authorized


def test_ac08_exact_rank_order_weighted_scores_and_source_filter(service: DecisionService) -> None:
    result = service.discover_candidates(CandidatesRequest())
    assert result.completeness == "COMPLETE"
    assert isinstance(result.structured_result, CandidateDiscovery)
    actual = result.structured_result.candidates
    assert [dict((key, getattr(row, key)) for key in expected) for row, expected in zip(
        actual, GOLDEN["candidate_order"], strict=True,
    )] == GOLDEN["candidate_order"]
    assert [row.overlap_percent for row in actual] == [Decimal("100.0"), Decimal("100.0"), Decimal("62.5")]
    assert [row.technical_fit for row in actual] == ["PASS", "PASS", "UNKNOWN"]
    assert actual[-1].observed_capability_gaps == ("K03",)
    assert actual[-1].mandatory_capability_gaps == ("K03",)
    filtered = service.discover_candidates(CandidatesRequest(source_id="A12")).structured_result
    assert isinstance(filtered, CandidateDiscovery)
    assert filtered.candidates == (actual[0],)


@pytest.mark.parametrize("expected", GOLDEN["consolidation"], ids=["AC09-CRM", "AC10-SMS", "AC11-reporting"])
def test_golden_consolidation_results_and_evidence(service: DecisionService, expected: dict) -> None:
    result, data = _consolidate(service, expected["source_id"], expected["target_id"])
    actual = {**asdict(data), **asdict(data.financial)}
    for key, expected_value in expected.items():
        value = actual[key]
        assert (list(value) if isinstance(value, tuple) else value) == expected_value, key
    _assert_evidence(result, data)


def test_crm_exact_gap_lookups_are_linked_to_graph_coverage(service: DecisionService) -> None:
    result, _ = _consolidate(service, "A03", "A04")
    capability = next(item for item in result.findings if item.rule_id == "CON-01")
    control = next(item for item in result.findings if item.rule_id == "CON-02")
    assert capability.checks[0].relationship == "SUPPORTS"
    check, = control.checks
    assert check.target_id == "A04"
    assert check.relationship == "IMPLEMENTS"
    assert check.filters == {"control_id": "C02", "scope": "branch_records", "status": "ACTIVE"}
    assert check.matched_count == 0
    assert len(check.coverage_evidence_ids) == 3
    assert "baseline-v1:application_controls.json:CT004" in control.evidence_ids
    assert [item.rule_id for item in result.findings[:2]] == ["CON-01", "CON-02"]


def test_sms_migration_plan_and_control_match(service: DecisionService) -> None:
    result, data = _consolidate(service)
    assert len(data.impact.traversal.required_ids) == 6
    control, = data.scoped_controls
    assert control.outcome == "MATCHED"
    assert control.control.scope == "customer_messaging"
    assert {"CT005", "CT006"} <= {reference.rsplit(":", 1)[-1] for reference in control.evidence_ids}
    changes = [action for action in data.migration_plan if action.stage == 3]
    assert [action.action_id for action in changes] == [
        "INTEGRATION:I010", "INTEGRATION:I037", "PROCESS_STEP:S007", "PROCESS_STEP:S012",
    ]
    assert all("A11" in action.description and action.status == "UNVERIFIED" for action in changes)
    assert all(action.responsible_team_id and action.responsible_team != "UNKNOWN" for action in changes)
    descriptions = " ".join(action.description.lower() for action in data.migration_plan)
    assert all(word in descriptions for word in ("consent", "cutover", "rollback", "approval"))
    assert result.completeness == "COMPLETE"


@pytest.mark.parametrize("expected", GOLDEN["retirement"], ids=["AC12-CRM", "AC12-SMS", "AC12-reporting"])
def test_golden_direct_retirement_results(service: DecisionService, expected: dict) -> None:
    result, data = _retire(service, expected["application_id"])
    actual = asdict(data)
    for key, expected_value in expected.items():
        value = actual[key]
        assert (list(value) if isinstance(value, tuple) else value) == expected_value, key
    assert data.resource_inventory
    _assert_evidence(result, data)


def _change_record(record_id: str, **fields):
    def update(records: list[dict]) -> list[dict]:
        next(record for record in records if record["id"] == record_id).update(fields)
        return records
    return update


def _drop_record(record_id: str):
    return lambda records: [record for record in records if record["id"] != record_id]


def _modified_store(tmp_path: Path, changes: dict) -> Path:
    data = shutil.copytree(ROOT / "data", tmp_path / "data")
    manifest_path = data / "manifest.json"
    manifest = json.loads(manifest_path.read_bytes())
    for entry in manifest["files"]:
        if entry["name"] not in changes:
            continue
        source = data / entry["path"]
        envelope = json.loads(source.read_bytes())
        envelope["records"] = changes[entry["name"]](envelope["records"])
        raw = json.dumps(envelope).encode("utf-8")
        source.write_bytes(raw)
        entry["sha256"] = hashlib.sha256(raw).hexdigest()
        entry["record_count"] = len(envelope["records"])
    manifest_path.write_text(json.dumps(manifest), encoding="utf-8")
    store = tmp_path / "graph"
    ingest_baseline(manifest_path, store)
    return store


@contextmanager
def _modified_service(tmp_path: Path, changes: dict):
    with RelateGraph(_modified_store(tmp_path, changes), read_only=True) as graph:
        yield DecisionService(graph)


@pytest.mark.parametrize(
    ("update", "decision", "rule"),
    [
        (_drop_record("M02"), "INSUFFICIENT_EVIDENCE", "CON-05"),
        (_change_record("M02", technical_fit="UNKNOWN"), "INSUFFICIENT_EVIDENCE", "CON-05"),
        (_change_record("M02", technical_fit="FAIL", data_disposition="UNKNOWN"), "BLOCKED", "CON-04"),
        (_change_record("M02", data_disposition="UNKNOWN"), "INSUFFICIENT_EVIDENCE", "CON-05"),
    ], ids=["missing-option", "unknown-fit", "failed-fit-precedence", "unknown-disposition"],
)
def test_ac13_directional_migration_evidence(tmp_path: Path, update, decision: str, rule: str) -> None:
    with _modified_service(tmp_path, {"migration_options": update}) as service:
        result, data = _consolidate(service)
    assert data.decision == decision
    assert rule in {item.rule_id for item in result.findings}
    if data.migration_option_id is None:
        assert data.financial.net_annual_savings_usd is None
        assert data.financial.gross_avoided_annual_cost_usd == 95000
        assert data.financial.unavailable_reasons["one_time_migration_cost_usd"] == "MISSING_MIGRATION_OPTION"
        check = next(item.checks[0] for item in result.findings if item.finding_id == "CON-05:option")
        assert check.target_id == "A11" and check.filters["source_id"] == "A12"
        assert check.matched_count == 0 and check.coverage_evidence_ids


@pytest.mark.parametrize(
    ("dataset", "record_id", "fields", "net", "benefit", "payback", "reason", "decision"),
    [
        ("applications", "A12", {"annual_run_cost_usd": None}, None, None, None, "UNKNOWN_FINANCIAL_INPUTS", "INSUFFICIENT_EVIDENCE"),
        ("migration_options", "M02", {"target_incremental_annual_cost_usd": None}, None, None, None, "UNKNOWN_FINANCIAL_INPUTS", "INSUFFICIENT_EVIDENCE"),
        ("migration_options", "M02", {"one_time_migration_cost_usd": None}, 70000, None, None, "UNKNOWN_FINANCIAL_INPUTS", "INSUFFICIENT_EVIDENCE"),
        ("migration_options", "M02", {"target_incremental_annual_cost_usd": 95000}, 0, -60000, None, "NO_POSITIVE_SAVINGS", "CONDITIONAL"),
        ("applications", "A12", {"annual_run_cost_usd": 0}, -25000, -135000, None, "NO_POSITIVE_SAVINGS", "CONDITIONAL"),
        ("migration_options", "M02", {"one_time_migration_cost_usd": 0}, 70000, 210000, Decimal("0.0"), None, "CONDITIONAL"),
    ], ids=["source-null", "incremental-null", "migration-null", "break-even", "source-zero", "migration-zero"],
)
def test_ac13_financial_boundaries(tmp_path: Path, dataset, record_id, fields, net, benefit, payback, reason, decision) -> None:
    with _modified_service(tmp_path, {dataset: _change_record(record_id, **fields)}) as service:
        result, data = _consolidate(service)
    financial = data.financial
    assert data.decision == decision
    assert financial.net_annual_savings_usd == net
    assert financial.three_year_net_benefit_usd == benefit
    assert financial.payback_months_display == payback
    assert financial.unavailable_reasons.get("payback_months_display") == reason
    assert any(item.rule_id == "CON-11" for item in result.findings) == (reason == "NO_POSITIVE_SAVINGS")


def test_ac14_partial_control_coverage_prevents_unsupported_absence_blockers(tmp_path: Path) -> None:
    def partial(records):
        next(record for record in records if record["area"] == "application_controls")["status"] = "PARTIAL"
        return records

    changes = {"coverage": partial, "application_controls": _drop_record("CT008")}
    with _modified_service(tmp_path, changes) as service:
        consolidated, reporting = _consolidate(service, "A18", "A19")
        retired, reporting_retirement = _retire(service, "A18")
        crm_result, crm = _consolidate(service, "A03", "A04")
        _, crm_retirement = _retire(service, "A03")
    assert reporting.decision == reporting_retirement.decision == "INSUFFICIENT_EVIDENCE"
    assert reporting.mandatory_control_gaps == () and reporting_retirement.sole_mandatory_controls == ()
    assert reporting.scoped_controls[0].outcome == "UNKNOWN"
    assert not any(item.rule_id == "CON-02" and item.status == "HARD_BLOCKER" for item in consolidated.findings)
    assert not any(item.rule_id == "RET-04" for item in retired.findings)
    assert any(item.rule_id == "CON-03" and item.checks for item in consolidated.findings)
    assert any(item.rule_id == "RET-05" for item in retired.findings)
    assert crm.decision == crm_retirement.decision == "BLOCKED"
    assert crm_result.findings[0].rule_id == "CON-01"


@pytest.mark.parametrize(
    ("fields", "decision", "retirement", "rule"),
    [
        ({"scope": "other_scope"}, "BLOCKED", "BLOCKED", "CON-02"),
        ({"implementation_status": "NON_COMPLIANT"}, "BLOCKED", "BLOCKED", "CON-02"),
        ({"implementation_status": "UNKNOWN"}, "INSUFFICIENT_EVIDENCE", "INSUFFICIENT_EVIDENCE", "CON-03"),
    ], ids=["different-scope", "noncompliant", "unknown-alternative"],
)
def test_control_matching_requires_exact_scope_and_compliance(tmp_path: Path, fields, decision, retirement, rule) -> None:
    with _modified_service(tmp_path, {"application_controls": _change_record("CT008", **fields)}) as service:
        result, data = _consolidate(service, "A18", "A19")
        retirement_result, retirement_data = _retire(service, "A18")
    assert data.decision == decision and retirement_data.decision == retirement
    assert any(item.rule_id == rule for item in result.findings)
    if retirement == "INSUFFICIENT_EVIDENCE":
        assert retirement_data.sole_mandatory_controls == ()
        assert any(item.rule_id == "RET-05" and "Alternative" in item.message for item in retirement_result.findings)


def test_missing_primary_mappings_are_unscored_and_never_divide_by_zero(tmp_path: Path) -> None:
    def remove_primary(records):
        for record in records:
            if record["application_id"] == "A18" and record["role"] == "PRIMARY":
                record["role"] = "SUPPORTING"
        return records

    with _modified_service(tmp_path, {"application_capabilities": remove_primary}) as service:
        ranked = service.discover_candidates(CandidatesRequest(source_id="A18")).structured_result
        result, assessment = _consolidate(service, "A18", "A19")
    assert isinstance(ranked, CandidateDiscovery)
    assert ranked.candidates == () and ranked.unscored_source_ids == ("A18",)
    assert assessment.capabilities.weighted_overlap is None
    assert assessment.capabilities.source_coverage is None
    assert assessment.decision == "BLOCKED"
    assert any(item.rule_id == "CON-10" for item in result.findings)


def test_resource_inventory_alone_does_not_force_retirement_review(tmp_path: Path) -> None:
    with _modified_service(tmp_path, {"process_steps": _change_record("S014", status="INACTIVE")}) as service:
        result, data = _retire(service, "A18")
    assert data.decision == "READY_FOR_REVIEW"
    assert data.resource_inventory
    assert {item.status for item in result.findings} == {"INVENTORY"}


def test_unknown_capability_coverage_makes_ranking_partial_and_absence_unproven(tmp_path: Path) -> None:
    def unknown(records):
        next(record for record in records if record["area"] == "application_capabilities")["status"] = "UNKNOWN"
        return records

    def remove_target_capability(records):
        return [record for record in records if record["application_id"] != "A19"]

    changes = {"coverage": unknown, "application_capabilities": remove_target_capability}
    with _modified_service(tmp_path, changes) as service:
        candidates = service.discover_candidates(CandidatesRequest())
        result, data = _consolidate(service, "A18", "A19")
        _, retirement = _retire(service, "A18")
    assert candidates.completeness == "PARTIAL"
    assert data.decision == retirement.decision == "INSUFFICIENT_EVIDENCE"
    assert data.capabilities.missing_primary_ids
    assert data.mandatory_capability_gaps == ()
    assert {item.rule_id for item in result.findings}.isdisjoint({"CON-01", "CON-10"})


def test_noncompliant_source_preserves_scope_and_requires_remediation_review(tmp_path: Path) -> None:
    with _modified_service(tmp_path, {"application_controls": _change_record("CT007", implementation_status="NON_COMPLIANT")}) as service:
        result, data = _consolidate(service, "A18", "A19")
    assert data.decision == "READY_FOR_PLANNING"
    assert data.scoped_controls[0].outcome == "MATCHED"
    assert data.scoped_controls[0].source_status == "NON_COMPLIANT"
    assert any(item.status == "ADVISORY" and "Remediate" in item.message for item in result.findings)


def test_recorded_approval_does_not_authorize_retirement(tmp_path: Path) -> None:
    with _modified_service(tmp_path, {"migration_options": _change_record("M03", approval_status="APPROVED")}) as service:
        _, data = _consolidate(service, "A18", "A19")
    assert data.recorded_approval_status == "APPROVED"
    assert data.decision == "READY_FOR_PLANNING"
    assert data.human_approval_required and not data.execution_authorized


def test_missing_graph_owner_is_explicit_in_the_retirement_plan(tmp_path: Path) -> None:
    store = _modified_store(tmp_path, {})
    with RelateGraph(store) as graph:
        graph.execute(
            "MATCH (:Application {id:$application, snapshot_id:$snapshot})-[ownership:OWNED_BY {snapshot_id:$snapshot}]->() DELETE ownership",
            {"application": "A18", "snapshot": "baseline-v1"},
        )
    with RelateGraph(store, read_only=True) as graph:
        result, data = _retire(DecisionService(graph), "A18")
    assert data.decision == "INSUFFICIENT_EVIDENCE"
    assert any(item.rule_id == "RET-05" and "A18" in item.message for item in result.findings)
    assert data.migration_plan[0].responsible_team_id is None
    assert data.migration_plan[0].responsible_team == "UNKNOWN"


def test_capped_impact_retains_known_direct_obligations(service: DecisionService) -> None:
    result, data = _consolidate(service, depth=1)
    assert result.truncated and data.decision == "INSUFFICIENT_EVIDENCE"
    assert data.required_inbound_integration_ids == ("I010", "I037")
    retired, retirement = _retire(service, "A12", depth=1)
    assert retired.truncated and retirement.decision == "BLOCKED"
    assert retirement.required_process_step_ids == ("S007", "S012")


@pytest.mark.parametrize(
    ("source", "target", "code"), [("A12", "A12", "SAME_APPLICATION"), ("A11", "A04", "INELIGIBLE_LIFECYCLE"),
                                  ("A12", "A03", "INELIGIBLE_LIFECYCLE")],
)
def test_invalid_pair_is_rejected(service: DecisionService, source: str, target: str, code: str) -> None:
    with pytest.raises(AnalysisError) as raised:
        _consolidate(service, source, target)
    assert raised.value.code == code


def test_phase3_cli_serializes_exact_estimates_from_the_graph(baseline_store: Path) -> None:
    command = [sys.executable, "-m", "graphmind.cli", "consolidate", "A12", "A11",
               "--store", str(baseline_store), "--snapshot", "baseline-v1"]
    result = subprocess.run(command, check=True, capture_output=True, text=True, timeout=10)
    data = json.loads(result.stdout)["structured_result"]
    assert data["decision"] == "CONDITIONAL"
    assert data["financial"]["net_annual_savings_usd"] == 70000
    assert data["financial"]["payback_months_display"] == "10.3"
