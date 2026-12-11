import sys
from pathlib import Path

import pytest
from streamlit.testing.v1 import AppTest

from graphmind.cli import main
from graphmind.graph.assessments import AssessmentRepository
from graphmind.graph.relate import RelateGraph
from graphmind.ingestion.baseline import graph_health, ingest_baseline

ROOT = Path(__file__).resolve().parents[2]
MANIFEST = ROOT / "data/manifest.json"
APP = ROOT / "src/graphmind/ui/app.py"


@pytest.fixture()
def workspace(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> tuple[AppTest, Path]:
    store = tmp_path / "graph"
    ingest_baseline(MANIFEST, store)
    monkeypatch.setenv("GRAPHMIND_UI_STORE", str(store))
    monkeypatch.setenv("GRAPHMIND_UI_MANIFEST", str(MANIFEST))
    return AppTest.from_file(str(APP), default_timeout=20).run(), store


def _navigate(app: AppTest, page: str) -> None:
    app.radio(key="workspace_page").set_value(page).run()
    assert not app.exception
    assert not app.error


def _click(app: AppTest, label: str) -> None:
    next(button for button in app.button if button.label == label).click().run()
    assert not app.exception


def _metrics(app: AppTest) -> dict[str, str]:
    return {item.label: item.value for item in app.metric}


def test_ui_launcher_initializes_store_and_selects_llm(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    store = tmp_path / "workspace"

    def launch(*, args, prog_name, standalone_mode):
        monkeypatch.setattr(sys, "argv", [str(APP), *args[args.index("--") + 1:]])
        app = AppTest.from_file(str(APP)).run()
        assert not app.exception and not app.error
        assert _metrics(app)["Active applications"] == "20"
        mode = app.sidebar.radio(key="agent_mode")
        assert mode.value == "LLM"
        mode.set_value("OFFLINE").run()
        assert app.sidebar.radio(key="agent_mode").value == "OFFLINE"

    monkeypatch.setattr("streamlit.web.cli.main", launch)
    assert main(["ui", "--store", str(store), "--manifest", str(MANIFEST), "--init", "--mode", "LLM"]) == 0
    assert graph_health(store).current_snapshot_id == "baseline-v1"


def test_ac20_workspaces_use_real_relates_services(workspace: tuple[AppTest, Path]) -> None:
    app, store = workspace
    assert not app.exception and not app.error
    assert _metrics(app) == {
        "Active applications": "20", "Legacy applications": "3", "Annual run cost": "$4,580,000",
        "Active integrations": "41", "Capabilities": "18",
    }
    assert any("Synthetic metadata" in item.value for item in app.caption)
    assert any("Relate 1.6.0" in item.value and "baseline-v1" in item.value for item in app.sidebar.caption)
    assert app.sidebar.radio(key="agent_mode").value == "OFFLINE"

    _navigate(app, "Graph explorer")
    app.text_input(key="explorer_search").set_value("Legacy CRM").run()
    assert app.selectbox(key="explorer_entity").value == "A03"
    assert any("consumer → provider" in item.value for item in app.caption)
    assert app.get("graphviz_chart") and len(app.dataframe) >= 2
    path = next(item for item in app.selectbox if item.label == "Highlight an evidence path")
    path.set_value(0).run()
    assert app.dataframe[1].value["Selected path"].any()
    app.selectbox(key="integration_filter").set_value("Inactive only").run()
    edges = app.dataframe[1].value
    assert "baseline-v1:integrations.json:I041" in set(edges["Evidence"])

    _navigate(app, "Impact")
    app.selectbox(key="impact_entity").set_value("R01")
    _click(app, "Analyze impact")
    assert _metrics(app) == {"Required": "12", "Potential only": "0", "Direct": "2", "Transitive": "10"}
    assert any("Customer PostgreSQL" in item.value for item in app.subheader)

    _navigate(app, "Consolidation")
    app.selectbox(key="consolidation_source").set_value("A03")
    app.selectbox(key="consolidation_target").set_value("A04")
    _click(app, "Assess consolidation")
    assert any("BLOCKED" in item.value for item in app.subheader)
    assert any("CON-01" in table.value.to_string() and "CON-02" in table.value.to_string() for table in app.dataframe)

    _navigate(app, "Retirement")
    app.selectbox(key="retirement_entity").set_value("A18")
    _click(app, "Assess retirement")
    assert any("REVIEW_REQUIRED" in item.value for item in app.subheader)
    assert all(button.label != "Retire now" for button in app.button)
    assert any("Human architecture, risk, and business approval" in message.value for message in app.info)

    _navigate(app, "Agent")
    _click(app, "Run example")
    assert any("OFFLINE · COMPLETED" in item.value for item in app.caption)
    assert any("70,000" in item.value for item in app.text)
    assert any("compare_controls" in table.value.to_string() for table in app.dataframe)
    _click(app, "Open in graph explorer")
    assert app.radio(key="workspace_page").value == "Graph explorer"
    assert app.selectbox(key="explorer_entity").value == "A12"

    _navigate(app, "Data & history")
    assert any("Original snapshot · baseline-v1" in item.value for item in app.caption)
    with RelateGraph(store, read_only=True) as graph:
        assert len(AssessmentRepository(graph).list()) == 4


def test_ac20_demo_actions_require_confirmation_and_preserve_history(workspace: tuple[AppTest, Path]) -> None:
    app, store = workspace
    _navigate(app, "Agent")
    _click(app, "Run example")
    _navigate(app, "Data & history")
    _click(app, "Apply change batch")
    assert any("CONFIRMATION_REQUIRED" in item.value for item in app.error)
    assert graph_health(store).current_snapshot_id == "baseline-v1"

    app.selectbox(key="demo_change").set_value("CH_BAD · Invalid provider")
    app.checkbox(key="confirm_change_baseline-v1").check()
    _click(app, "Apply change batch")
    assert any("A999" in item.value for item in app.error)
    assert graph_health(store).current_snapshot_id == "baseline-v1"

    app.selectbox(key="demo_change").set_value("CH001 · SMS integration remap")
    app.checkbox(key="confirm_change_baseline-v1").check()
    _click(app, "Apply change batch")
    assert not app.error and graph_health(store).current_snapshot_id == "after-ch001"
    assert any("Original snapshot · baseline-v1" in item.value for item in app.caption)
    app.selectbox(key="comparison_app").set_value("A12")
    _click(app, "Compare snapshots")
    compare = next(item.value for item in app.dataframe if "Required IDs" in item.value.columns)
    assert list(compare["Required"]) == [6, 5]

    _click(app, "Select baseline")
    assert any("CONFIRMATION_REQUIRED" in item.value for item in app.error)
    assert graph_health(store).current_snapshot_id == "after-ch001"
    app.checkbox(key="confirm_reset_after-ch001").check()
    _click(app, "Select baseline")
    assert not app.error and graph_health(store).current_snapshot_id == "baseline-v1"
    assert any("Original snapshot · baseline-v1" in item.value for item in app.caption)
