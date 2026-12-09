"""Bounded reachability and evidence paths over Relate adjacency reads."""

from collections import defaultdict, deque
from dataclasses import dataclass

from graphmind.graph.queries import EntityFact, GraphQueries
from graphmind.models.analysis import (
    Direction, Evidence, EvidencePath, ImpactClass, Limitation, Link, ReachedApplication, TraversalData,
)

Path = tuple[Link, ...]
Adjacency = dict[str, tuple[Link, ...]]

MAX_APPLICATIONS = 1000
MAX_EDGES = 2000
MAX_PATHS = 3


@dataclass(frozen=True)
class Walk:
    data: TraversalData
    evidence: tuple[Evidence, ...]
    limitations: tuple[Limitation, ...]


def traverse(
    graph: GraphQueries, root: EntityFact, direction: Direction, max_depth: int
) -> Walk:
    root_id = root.entity.id
    resource = root.entity.entity_type == "Resource"
    hops = {root_id: 0}
    applications = {} if resource else {root_id: root}
    evidence = {root.evidence.evidence_id: root.evidence}
    links: dict[str, list[Link]] = defaultdict(list)
    limitations: dict[str, Limitation] = {}
    frontier = [root_id]
    examined = 0

    for depth in range(1, max_depth + 1):
        remaining = MAX_EDGES - examined
        neighbors = graph.neighbors(frontier, direction, remaining + 1, resource_root=resource and depth == 1)
        if len(neighbors) > remaining:
            limitations["EDGE_LIMIT"] = Limitation("EDGE_LIMIT", f"Traversal reached the {MAX_EDGES} edge limit.")

        next_frontier = []
        for neighbor in neighbors[:remaining]:
            examined += 1
            link = neighbor.link
            if link.end_id not in hops:
                if len(applications) == MAX_APPLICATIONS:
                    limitations["APPLICATION_LIMIT"] = Limitation(
                        "APPLICATION_LIMIT", f"Traversal reached the {MAX_APPLICATIONS} visited application limit."
                    )
                    continue
                hops[link.end_id] = depth
                applications[link.end_id] = neighbor.application
                evidence[neighbor.application.evidence.evidence_id] = neighbor.application.evidence
                next_frontier.append(link.end_id)
            links[link.start_id].append(link)
            evidence[neighbor.evidence.evidence_id] = neighbor.evidence

        frontier = sorted(next_frontier)
        if not frontier or "EDGE_LIMIT" in limitations:
            break

    adjacency = {node: tuple(sorted(edges, key=lambda link: link.link_id)) for node, edges in links.items()}
    required_hops = _required_reachability(adjacency, root_id, max_depth)
    if not limitations and (
        _has_beyond_depth(graph, direction, hops, max_depth, required_only=False)
        or _has_beyond_depth(graph, direction, required_hops, max_depth, required_only=True)
    ):
        limitations["DEPTH_LIMIT"] = Limitation(
            "DEPTH_LIMIT", f"Additional reachability exists beyond the requested depth of {max_depth}."
        )

    reached = []
    for application_id in sorted(hops.keys() - {root_id}):
        required = application_id in required_hops
        classification: ImpactClass = "REQUIRED" if required else "POTENTIAL_ONLY"
        paths = evidence_paths(adjacency, root_id, application_id, max_depth, required)
        reached.append(ReachedApplication(applications[application_id].entity, classification, hops[application_id], paths))

    direct_links = tuple(link for link in adjacency.get(root_id, ()) if link.end_id != root_id)
    direct = {link.end_id for link in direct_links}
    direct_required = {link.end_id for link in direct_links if link.required}
    legend = "Traversal follows consumer → provider dependency arrows."
    if direction == "CONSUMERS":
        legend = "Traversal follows dependency arrows in reverse, from provider to consumer."
    if resource:
        legend = "Traversal reverses RUNS_ON from resource to app, then DEPENDS_ON from provider to consumer."
    data = TraversalData(
        direction=direction,
        direction_legend=legend,
        max_depth=max_depth,
        applications=tuple(reached),
        direct_ids=tuple(sorted(direct)),
        direct_required_ids=tuple(sorted(direct_required)),
        direct_optional_only_ids=tuple(sorted(direct - direct_required)),
        transitive_ids=tuple(app.application.id for app in reached if app.minimum_hops > 1),
        required_ids=tuple(app.application.id for app in reached if app.classification == "REQUIRED"),
        potential_only_ids=tuple(app.application.id for app in reached if app.classification == "POTENTIAL_ONLY"),
        minimum_hops={app.application.id: app.minimum_hops for app in reached},
        direct_links=direct_links,
        direct_integration_ids=tuple(link.link_id for link in direct_links if link.relationship == "DEPENDS_ON"),
        direct_resource_link_ids=tuple(link.link_id for link in direct_links if link.relationship == "RUNS_ON"),
        cycle_detected=_has_cycle(adjacency, hops),
        visited_applications=len(applications),
        traversed_edges=examined,
    )
    return Walk(data, tuple(evidence.values()), tuple(limitations.values()))


def _has_beyond_depth(
    graph: GraphQueries, direction: Direction, hops: dict[str, int], depth: int, *, required_only: bool
) -> bool:
    frontier = sorted(node for node, distance in hops.items() if distance == depth)
    return bool(frontier and graph.neighbors(
        frontier, direction, 1, exclude=tuple(sorted(hops)), required_only=required_only
    ))


def _required_reachability(adjacency: Adjacency, root: str, max_depth: int) -> dict[str, int]:
    # Every prefix of a bounded required path was also reachable in the all-edge pass.
    hops = {root: 0}
    queue = deque([root])
    while queue:
        node = queue.popleft()
        if hops[node] == max_depth:
            continue
        for link in adjacency.get(node, ()):
            if link.required and link.end_id not in hops:
                hops[link.end_id] = hops[node] + 1
                queue.append(link.end_id)
    return hops


def _has_cycle(adjacency: Adjacency, hops: dict[str, int]) -> bool:
    # A topological pass counts each parallel edge on both insertion and removal.
    incoming = dict.fromkeys(hops, 0)
    for edges in adjacency.values():
        for link in edges:
            incoming[link.end_id] += 1

    queue = deque(node for node, count in incoming.items() if count == 0)
    removed = 0
    while queue:
        node = queue.popleft()
        removed += 1
        for link in adjacency.get(node, ()):
            incoming[link.end_id] -= 1
            if incoming[link.end_id] == 0:
                queue.append(link.end_id)
    return removed != len(hops)


def _path_key(path: Path) -> tuple[int, tuple[str, ...]]:
    return len(path), tuple(link.link_id for link in path)


def _shortest_path(
    adjacency: Adjacency,
    start: str,
    target: str,
    depth: int,
    *,
    required_only: bool = False,
    excluded_nodes: frozenset[str] = frozenset(),
    excluded_links: frozenset[Link] = frozenset(),
) -> Path | None:
    queue: deque[tuple[str, Path]] = deque([(start, ())])
    visited = {start, *excluded_nodes}
    while queue:
        node, path = queue.popleft()
        if node == target:
            return path
        if len(path) == depth:
            continue
        for link in adjacency.get(node, ()):
            if link in excluded_links or link.end_id in visited or (required_only and not link.required):
                continue
            visited.add(link.end_id)
            queue.append((link.end_id, (*path, link)))
    return None


def evidence_paths(
    adjacency: Adjacency, root: str, target: str, max_depth: int, required: bool
) -> tuple[EvidencePath, ...]:
    """Use Yen's algorithm for the first three loopless paths in a directed multigraph."""
    shortest = _shortest_path(adjacency, root, target, max_depth)
    if shortest is None:
        return ()
    paths = [shortest]
    candidates: set[Path] = set()
    while len(paths) < MAX_PATHS:
        for index, edge in enumerate(paths[-1]):
            prefix = paths[-1][:index]
            excluded = frozenset(
                path[index] for path in paths if len(path) > index and path[:index] == prefix
            )
            spur = _shortest_path(
                adjacency, edge.start_id, target, max_depth - index,
                excluded_nodes=frozenset(link.start_id for link in prefix), excluded_links=excluded,
            )
            if spur is not None:
                candidates.add(prefix + spur)
        candidates.difference_update(paths)
        if not candidates:
            break
        selected = min(candidates, key=_path_key)
        candidates.remove(selected)
        paths.append(selected)

    if required and not any(all(link.required for link in path) for path in paths):
        required_path = _shortest_path(adjacency, root, target, max_depth, required_only=True)
        if required_path is not None:
            paths = sorted([*paths[:MAX_PATHS - 1], required_path], key=_path_key)

    return tuple(
        EvidencePath(
            (root, *(link.end_id for link in path)), tuple(link.link_id for link in path),
            tuple(link.relationship for link in path), tuple(link.evidence_id for link in path),
            all(link.required for link in path),
        )
        for path in paths
    )
