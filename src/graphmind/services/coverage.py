"""Evaluate coverage declarations for a pinned snapshot."""

from dataclasses import dataclass

from graphmind.graph.queries import GraphQueries
from graphmind.graph.snapshots import SnapshotInfo
from graphmind.models.analysis import Completeness, Evidence, Limitation


@dataclass(frozen=True)
class CoverageReport:
    completeness: Completeness
    limitations: tuple[Limitation, ...]
    complete_areas: frozenset[str]
    evidence_by_area: dict[str, str]

    def covers(self, areas: tuple[str, ...]) -> bool:
        return self.complete_areas.issuperset(areas)

    def references(self, areas: tuple[str, ...]) -> tuple[str, ...]:
        return tuple(sorted(self.evidence_by_area[area] for area in areas if area in self.evidence_by_area))


def check_coverage(
    graph: GraphQueries, snapshot: SnapshotInfo, areas: tuple[str, ...], evidence: dict[str, Evidence]
) -> CoverageReport:
    facts = {fact.area: fact for fact in graph.coverage(areas)}
    limitations = []
    complete = set()
    references = {}
    usable = False
    for area in sorted(areas):
        fact = facts.get(area)
        if fact is None:
            limitations.append(Limitation("COVERAGE_MISSING", f"No coverage record for {area} at {snapshot.snapshot_id}."))
            continue

        evidence_id = fact.evidence.evidence_id
        evidence[evidence_id] = fact.evidence
        references[area] = evidence_id
        if fact.as_of != snapshot.as_of or fact.scope != "ALL_ACTIVE_PROD_APPLICATIONS":
            limitations.append(Limitation(
                "COVERAGE_SCOPE", f"Coverage for {area} does not match the snapshot date or active PROD scope.",
                (evidence_id,),
            ))
            continue
        usable |= fact.status in {"COMPLETE", "PARTIAL"}
        if fact.status == "COMPLETE":
            complete.add(area)
        else:
            limitations.append(Limitation(
                "COVERAGE_INCOMPLETE", f"Coverage for {area} is {fact.status}.", (evidence_id,),
            ))
    completeness: Completeness = "COMPLETE" if not limitations else "PARTIAL" if usable else "UNKNOWN"
    return CoverageReport(completeness, tuple(limitations), frozenset(complete), references)
