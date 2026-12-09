import hashlib
import json
import shutil
import subprocess
import sys
from pathlib import Path

import pytest

from graphmind.graph.relate import RelateGraph
from graphmind.ingestion.baseline import ingest_baseline
from graphmind.models.analysis import AnalysisRequest, EntityContextData, ImpactData, TraversalData
from graphmind.services import traversal
from graphmind.services.analysis import AnalysisError, AnalysisService

DATA = Path(__file__).resolve().parents[2] / "data"
FIXTURES = Path(__file__).resolve().parents[1] / "fixtures"
GOLDEN = json.loads((FIXTURES / "expected_impact.json").read_bytes())


@pytest.fixture(scope="module")
def baseline_store(tmp_path_factory: pytest.TempPathFactory) -> Path:
    store = tmp_path_factory.mktemp("phase2") / "baseline"
    ingest_baseline(DATA / "manifest.json", store)
    return store


@pytest.fixture()
def analysis(baseline_store: Path):
    with RelateGraph(baseline_store, read_only=True) as graph:
        yield AnalysisService(graph)


def _impact(service: AnalysisService, root_id: str, depth: int = 8):
    result = service.analyze(AnalysisRequest(analysis_type="IMPACT", target_id=root_id, max_depth=depth))
    assert isinstance(result.structured_result, ImpactData)
    return result, result.structured_result


@pytest.mark.parametrize("root_id", sorted(GOLDEN["expected"]))
def test_exact_golden_impact_sets_and_minimum_hops(analysis: AnalysisService, root_id: str) -> None:
    result, impact = _impact(analysis, root_id, GOLDEN["max_depth"])
    walk = impact.traversal
    expected = GOLDEN["expected"][root_id]

    assert result.snapshot_id == GOLDEN["snapshot_id"]
    assert result.execution_status == "COMPLETED"
    assert result.completeness == "COMPLETE"
    assert not result.truncated
    assert list(walk.required_ids) == expected["required"]
    assert list(walk.potential_only_ids) == expected["potential_only"]
    assert list(walk.direct_ids) == expected["direct"]
    assert walk.minimum_hops == expected["minimum_hops"]
    assert not walk.cycle_detected
    assert root_id not in walk.minimum_hops
    assert sum(impact.criticality_counts.values()) == len(walk.applications)

    evidence_ids = {entry.evidence_id for entry in result.evidence}
    for app in walk.applications:
        assert 1 <= len(app.paths) <= 3
        assert app.paths == tuple(sorted(app.paths, key=lambda path: (len(path.link_ids), path.link_ids)))
        assert any(path.required for path in app.paths) == (app.classification == "REQUIRED")
        for path in app.paths:
            assert path.node_ids[0] == root_id
            assert path.node_ids[-1] == app.application.id
            assert len(path.node_ids) == len(set(path.node_ids)) == len(path.link_ids) + 1
            assert set(path.evidence_ids) <= evidence_ids


def test_entity_resolution_and_application_context(analysis: AnalysisService) -> None:
    for query in ("A05", "MDM", "mDm", "Customer Master"):
        resolution = analysis.resolve_entity(query)
        assert resolution.status == "RESOLVED"
        assert [entity.id for entity in resolution.candidates] == ["A05"]

    resolution = analysis.resolve_entity("Legacy")
    assert resolution.status == "NEEDS_CLARIFICATION"
    assert [entity.id for entity in resolution.candidates] == ["A03", "A12", "A18"]

    unknown = analysis.analyze(AnalysisRequest(analysis_type="IMPACT", target_id="Unknown Software"))
    assert unknown.execution_status == "NEEDS_CLARIFICATION"
    assert unknown.resolution.candidates == ()
    assert unknown.structured_result is None

    result = analysis.analyze(AnalysisRequest(analysis_type="ENTITY_CONTEXT", target_id="Customer Master"))
    context = result.structured_result
    assert isinstance(context, EntityContextData)
    assert context.details["id"] == "A05"
    assert [item.record["id"] for item in context.owners] == ["O02"]
    assert [item.record["id"] for item in context.resources] == ["R01"]
    assert [item.record["id"] for item in context.capabilities] == ["K17"]
    assert [item.record["id"] for item in context.controls] == ["C01"]
    assert {item.record["id"] for item in context.process_steps} == {"S002", "S006"}
    assert {item.record["id"] for item in context.integrations} >= {"I011", "I039"}


def test_customer_mdm_parallel_links_and_root_business_context(analysis: AnalysisService) -> None:
    result, impact = _impact(analysis, "A05")
    walk = impact.traversal
    assert walk.direct_integration_ids == ("I009", "I011", "I014", "I027", "I039")
    applications = {item.application.id: item for item in walk.applications}
    assert [path.link_ids for path in applications["A04"].paths] == [("I011",), ("I039",)]
    assert applications["A01"].paths[0].link_ids == ("I011", "I001")
    assert applications["A14"].paths[0].link_ids == ("I027", "I031")
    assert {process.id for process in impact.processes if process.classification == "REQUIRED"} == {
        "P01", "P02", "P03", "P04", "P05", "P06"
    }
    steps = {step.id: step for process in impact.processes for step in process.steps}
    assert steps["S002"].application_id == "A05"
    assert steps["S002"].classification == "REQUIRED"
    assert any("A05" in owner.application_ids and owner.id == "O02" for owner in impact.owners)
    assert any(control.scope == "customer_master" and control.mandatory for control in impact.controls)
    findings = {finding.finding_id: finding for finding in result.findings}
    assert findings["IMP-01:A04"].severity == "HIGH"
    assert findings["IMP-03:S002"].severity == "CRITICAL"


def test_shared_database_links_and_business_context(analysis: AnalysisService) -> None:
    result, impact = _impact(analysis, "R01")
    walk = impact.traversal
    assert walk.direct_resource_link_ids == ("AR001", "AR002")
    assert walk.direct_integration_ids == ()
    applications = {app.application.id: app for app in walk.applications}
    portal_path = applications["A01"].paths[0]
    assert portal_path.node_ids == ("R01", "A04", "A01")
    assert portal_path.relationships == ("RUNS_ON", "DEPENDS_ON")
    assert portal_path.link_ids == ("AR002", "I001")
    assert any(process.id == "P01" and process.classification == "REQUIRED" for process in impact.processes)
    assert any(owner.process_ids and owner.evidence_ids for owner in impact.owners)
    assert {"AR001", "AR002"} <= {entry.source_record_id for entry in result.evidence}


def test_optional_shortest_path_and_inactive_integration_history(analysis: AnalysisService) -> None:
    result, impact = _impact(analysis, "A11")
    applications = {app.application.id: app for app in impact.traversal.applications}
    assert applications["A02"].minimum_hops == 1
    assert applications["A02"].classification == "REQUIRED"
    assert impact.traversal.direct_optional_only_ids == ("A02", "A08")
    assert applications["A02"].paths[0].link_ids == ("I040",)
    assert not applications["A02"].paths[0].required
    assert any(path.link_ids == ("I012", "I005") and path.required for path in applications["A02"].paths)
    assert applications["A08"].paths[0].link_ids == ("I042",)
    assert applications["A08"].classification == "POTENTIAL_ONLY"
    findings = {finding.finding_id: finding for finding in result.findings}
    assert findings["IMP-02:A08"].severity == "MEDIUM"

    _, branch = _impact(analysis, "A03")
    assert "I041" not in branch.traversal.direct_integration_ids
    request = AnalysisRequest(analysis_type="ENTITY_CONTEXT", target_id="A03")
    active_context = analysis.analyze(request).structured_result
    historical_context = analysis.analyze(request, include_inactive=True).structured_result
    assert isinstance(active_context, EntityContextData) and isinstance(historical_context, EntityContextData)
    assert all(item.record["id"] != "I041" for item in active_context.integrations)
    assert any(item.record["id"] == "I041" and item.record["status"] == "INACTIVE"
               for item in historical_context.integrations)


def test_upstream_and_downstream_dependency_paths(analysis: AnalysisService) -> None:
    request = AnalysisRequest(analysis_type="DEPENDENCIES", target_id="A01")
    upstream = analysis.analyze(request, direction="PROVIDERS").structured_result
    assert isinstance(upstream, TraversalData)
    assert "A04" in upstream.direct_ids
    assert "A05" in upstream.transitive_ids
    mdm = next(item for item in upstream.applications if item.application.id == "A05")
    assert mdm.paths[0].node_ids == ("A01", "A04", "A05")
    assert mdm.paths[0].link_ids == ("I001", "I011")
    downstream = analysis.analyze(request, direction="CONSUMERS").structured_result
    assert isinstance(downstream, TraversalData)
    assert downstream.direction == "CONSUMERS"
    assert downstream.direct_ids == ()


def test_depth_limit_preserves_direct_paths_and_marks_partial(analysis: AnalysisService) -> None:
    result, impact = _impact(analysis, "A05", depth=1)

    assert result.truncated and result.completeness == "PARTIAL"
    assert result.execution_status == "PARTIAL"
    assert impact.traversal.direct_ids == tuple(GOLDEN["expected"]["A05"]["direct"])
    assert list(impact.traversal.minimum_hops.values()) == [1, 1, 1, 1]
    assert impact.traversal.transitive_ids == ()
    assert {issue.code for issue in result.limitations} == {"DEPTH_LIMIT"}
    assert any(finding.rule_id == "IMP-04" for finding in result.findings)


@pytest.mark.parametrize(
    ("limit", "value", "code"), [("MAX_APPLICATIONS", 3, "APPLICATION_LIMIT"), ("MAX_EDGES", 3, "EDGE_LIMIT")]
)
def test_traversal_capacity_flags_partial(
    analysis: AnalysisService, monkeypatch: pytest.MonkeyPatch, limit: str, value: int, code: str
) -> None:
    monkeypatch.setattr(traversal, limit, value)
    result, impact = _impact(analysis, "A05")

    assert result.truncated and result.completeness == "PARTIAL"
    assert code in {issue.code for issue in result.limitations}
    if limit == "MAX_APPLICATIONS":
        assert impact.traversal.visited_applications == value
    else:
        assert impact.traversal.traversed_edges == value


def _copy_sources(tmp_path: Path) -> tuple[Path, dict]:
    manifest_path = shutil.copytree(DATA, tmp_path / "data") / "manifest.json"
    return manifest_path, json.loads(manifest_path.read_bytes())


def _write_changed_source(manifest_path: Path, manifest: dict, source: str, envelope: dict) -> None:
    entry = next(item for item in manifest["files"] if item["name"] == source)
    raw = json.dumps(envelope).encode("utf-8")
    (manifest_path.parent / entry["path"]).write_bytes(raw)
    entry["sha256"] = hashlib.sha256(raw).hexdigest()
    entry["record_count"] = len(envelope["records"])


def test_cycle_fixture_terminates_and_excludes_root(tmp_path: Path) -> None:
    manifest_path, manifest = _copy_sources(tmp_path)
    change = json.loads((FIXTURES / "cycle_change.json").read_bytes())
    assert manifest["snapshot_id"] == change["base_snapshot_id"]
    manifest["snapshot_id"] = change["new_snapshot_id"]
    manifest["as_of"] = change["observed_at"]
    integrations = json.loads(manifest_path.with_name("integrations.json").read_bytes())
    integrations["records"].append(change["operations"][0]["record"])
    _write_changed_source(manifest_path, manifest, "integrations", integrations)
    coverage = json.loads(manifest_path.with_name("coverage.json").read_bytes())
    for record in coverage["records"]:
        record["as_of"] = manifest["as_of"]
    _write_changed_source(manifest_path, manifest, "coverage", coverage)
    manifest_path.write_text(json.dumps(manifest), encoding="utf-8")

    store = tmp_path / "cyclic"
    ingest_baseline(manifest_path, store)
    with RelateGraph(store, read_only=True) as graph:
        result, impact = _impact(AnalysisService(graph), "A05")

    assert result.snapshot_id == "cycle-test"
    assert impact.traversal.cycle_detected
    assert not result.truncated
    assert "A05" not in impact.traversal.minimum_hops
    assert "A05" not in impact.traversal.required_ids
    assert "I900" in {entry.source_record_id for entry in result.evidence}


def test_missing_and_partial_graph_coverage_produce_imp04(tmp_path: Path) -> None:
    manifest_path, manifest = _copy_sources(tmp_path)
    coverage = json.loads(manifest_path.with_name("coverage.json").read_bytes())
    coverage["records"] = [record for record in coverage["records"] if record["area"] != "integrations"]
    partial = next(record for record in coverage["records"] if record["area"] == "application_controls")
    partial["status"] = "PARTIAL"
    _write_changed_source(manifest_path, manifest, "coverage", coverage)
    manifest_path.write_text(json.dumps(manifest), encoding="utf-8")

    store = tmp_path / "incomplete"
    ingest_baseline(manifest_path, store)
    with RelateGraph(store, read_only=True) as graph:
        result, impact = _impact(AnalysisService(graph), "A05")

    assert result.completeness == "PARTIAL" and not result.truncated
    assert len(impact.traversal.required_ids) == 11
    issues = {issue.code: issue for issue in result.limitations}
    assert set(issues) == {"COVERAGE_MISSING", "COVERAGE_INCOMPLETE"}
    assert "integrations" in issues["COVERAGE_MISSING"].message
    assert issues["COVERAGE_MISSING"].evidence_ids == ()
    finding = next(finding for finding in result.findings if finding.rule_id == "IMP-04")
    assert finding.evidence_ids == (f"baseline-v1:coverage.json:{partial['id']}",)


def test_production_and_active_filters_apply_to_roots_and_neighbors(tmp_path: Path) -> None:
    manifest_path, manifest = _copy_sources(tmp_path)
    applications = json.loads(manifest_path.with_name("applications.json").read_bytes())
    next(app for app in applications["records"] if app["id"] == "A04")["status"] = "INACTIVE"
    next(app for app in applications["records"] if app["id"] == "A06")["environment"] = "NON_PROD"
    _write_changed_source(manifest_path, manifest, "applications", applications)
    manifest_path.write_text(json.dumps(manifest), encoding="utf-8")
    store = tmp_path / "scoped"
    ingest_baseline(manifest_path, store)

    with RelateGraph(store, read_only=True) as graph:
        service = AnalysisService(graph)
        _, impact = _impact(service, "A05")
        assert impact.traversal.direct_ids == ("A03", "A13")
        for target_id in ("A04", "A06"):
            with pytest.raises(AnalysisError) as raised:
                _impact(service, target_id)
            assert raised.value.code == "OUT_OF_SCOPE"
        context = service.analyze(AnalysisRequest(analysis_type="ENTITY_CONTEXT", target_id="A04"))
        assert context.completeness == "UNKNOWN"
        assert isinstance(context.structured_result, EntityContextData)


def test_phase2_cli_uses_the_reopened_store(baseline_store: Path) -> None:
    cli = [sys.executable, "-m", "graphmind.cli"]
    result = subprocess.run(
        [*cli, "impact", "A05", "--store", str(baseline_store), "--depth", "1", "--snapshot", "baseline-v1"],
        check=True, capture_output=True, text=True, timeout=10,
    )
    data = json.loads(result.stdout)
    assert data["structured_result"]["traversal"]["direct_ids"] == GOLDEN["expected"]["A05"]["direct"]
    assert data["execution_status"] == "PARTIAL"
    invalid = subprocess.run(
        [*cli, "impact", "A05", "--store", str(baseline_store), "--depth", "9"],
        capture_output=True, text=True, timeout=10,
    )
    assert invalid.returncode == 1
    assert json.loads(invalid.stderr)["error"]["code"] == "INVALID_PARAMETERS"
