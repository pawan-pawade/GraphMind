"""Build a bounded explorer diagram from graph-backed service results."""

import json
from dataclasses import dataclass

from graphmind.models.analysis import Direction, Entity, EntityContextData, EvidencePath, TraversalData

MAX_NODES = 100
MAX_EDGES = 300
COLORS = {
    "Application": "#dce9fb", "Resource": "#d7f4f0", "Integration": "#f2e5fd", "Capability": "#ebf2de",
    "Control": "#fce5dc", "ProcessStep": "#fff0c9", "Owner": "#e9eef3",
}


@dataclass(frozen=True)
class Network:
    dot: str
    nodes: list[dict[str, str]]
    edges: list[dict[str, str | bool]]
    truncated: bool


def make_network(
    root: Entity, context: EntityContextData, traversal: TraversalData | None,
    direction: Direction, integration_filter: str, highlight: EvidencePath | None,
) -> Network:
    nodes: dict[str, dict[str, str]] = {}
    edges: dict[tuple[str, str, str, str], dict[str, str | bool]] = {}
    truncated = False
    names = {root.id: root.name}
    if traversal:
        names.update((item.application.id, item.application.name) for item in traversal.applications)

    def node(record_id: str, kind: str, name: str | None = None) -> bool:
        nonlocal truncated
        if record_id not in nodes:
            if len(nodes) >= MAX_NODES:
                truncated = True
                return False
            nodes[record_id] = {"ID": record_id, "Type": kind, "Name": name or names.get(record_id, record_id)}
        return True

    def edge(source: str, target: str, relationship: str, evidence: str, status: str = "ACTIVE", marked: bool = False) -> None:
        nonlocal truncated
        key = (source, target, relationship, evidence)
        if key in edges:
            return
        if len(edges) >= MAX_EDGES:
            truncated = True
            return
        edges[key] = {"From": source, "To": target, "Relationship": relationship,
                      "Evidence": evidence, "Status": status, "Selected path": marked}

    def path(item: EvidencePath, marked: bool = False) -> None:
        for index, relationship in enumerate(item.relationships):
            start, end = item.node_ids[index:index + 2]
            if not node(start, root.entity_type if start == root.id else "Application") or not node(end, "Application"):
                break
            if relationship == "RUNS_ON" or direction == "CONSUMERS":
                start, end = end, start
            edge(start, end, relationship, item.evidence_ids[index], marked=marked)

    node(root.id, root.entity_type)
    if highlight:
        path(highlight, True)
    if traversal:
        for item in traversal.applications:
            for evidence_path in item.paths:
                path(evidence_path)

    for row in context.integrations:
        record = row.record
        if row.assignment["direction"] != direction:
            continue
        if integration_filter == "Inactive only" and record["status"] == "ACTIVE":
            continue
        consumer, provider, integration = record["consumer_id"], record["provider_id"], record["id"]
        if not (node(consumer, "Application") and node(provider, "Application")):
            continue
        evidence, = row.evidence_ids
        edge(consumer, provider, "DEPENDS_ON", evidence, record["status"])
        if node(integration, "Integration", record["name"]):
            edge(consumer, integration, "USES_INTEGRATION", evidence, record["status"])
            edge(integration, provider, "CONNECTS_TO", evidence, record["status"])

    related = (
        (context.owners, "Owner", "OWNED_BY"), (context.resources, "Resource", "RUNS_ON"),
        (context.capabilities, "Capability", "SUPPORTS"), (context.controls, "Control", "IMPLEMENTS"),
        (context.process_steps, "ProcessStep", "USES_APPLICATION"),
        (context.resource_dependents if integration_filter != "Inactive only" else (), "Application", "RUNS_ON"),
    )
    for rows, kind, relationship in related:
        for row in rows:
            record_id = row.record["id"]
            if not node(record_id, kind, row.record.get("name")):
                continue
            start, end = (root.id, record_id) if kind not in {"ProcessStep", "Application"} else (record_id, root.id)
            evidence = row.evidence_ids[0] if kind == "ProcessStep" else next(
                (reference for reference in row.evidence_ids if reference.endswith(f":{row.assignment.get('id')}")), row.evidence_ids[0],
            )
            edge(start, end, relationship, evidence)

    # Escape all data values before building DOT. Graph labels are display text only.
    quote = json.dumps
    dot = ["digraph {", 'graph [rankdir="LR", bgcolor="transparent"];', 'node [shape=box, style="rounded,filled", fontname="sans-serif"];']
    for node_data in nodes.values():
        record_id, kind = node_data["ID"], node_data["Type"]
        label = f"{record_id} · {kind}\n{node_data['Name']}"
        dot.append(f"{quote(record_id)} [label={quote(label)}, fillcolor={quote(COLORS[kind])}, fontcolor=\"#172536\"];")
    for row in edges.values():
        color = "#008378" if row["Selected path"] else "#687989"
        style = "dashed" if row["Status"] == "INACTIVE" else "solid"
        dot.append(f"{quote(row['From'])} -> {quote(row['To'])} [label={quote(row['Relationship'])}, color={quote(color)}, style={quote(style)}, penwidth={'3' if row['Selected path'] else '1'}];")
    dot.append("}")
    return Network("\n".join(dot), list(nodes.values()), list(edges.values()), truncated)
