from graphmind.models.analysis import Entity, EntityContextData, RelatedRecord
from graphmind.ui.network import MAX_NODES, make_network


def test_explorer_limits_nodes_and_keeps_dependency_arrow_direction() -> None:
    root = Entity("A01", "Provider", "Application", "ACTIVE", "PROD", "HIGH", "baseline-v1:applications.json:A01")
    integration_rows = tuple(RelatedRecord(
        {"id": f"I{index}", "name": "Consumer integration", "consumer_id": f"A{index:03}",
         "provider_id": "A01", "status": "ACTIVE"},
        {"direction": "CONSUMERS"}, (f"baseline-v1:integrations.json:I{index}",),
    ) for index in range(100, 220))
    chart = make_network(root, EntityContextData({}, integrations=integration_rows), None, "CONSUMERS", "Active only", None)
    assert chart.truncated and len(chart.nodes) == MAX_NODES
    assert chart.edges[0]["From"] == "A100" and chart.edges[0]["To"] == "A01"
    visible = {node["ID"] for node in chart.nodes}
    assert all(edge["From"] in visible and edge["To"] in visible for edge in chart.edges)
