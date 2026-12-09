from graphmind.models.analysis import Link
from graphmind.services.traversal import evidence_paths


def _link(id: str, start: str, end: str, required: bool) -> Link:
    return Link(start, end, id, "DEPENDS_ON", "API", "ACTIVE", required, f"test:integrations.json:{id}")


def test_three_paths_keep_the_best_required_witness_and_ignore_loops() -> None:
    adjacency = {
        "A": (_link("I1", "A", "D", False), _link("I2", "A", "D", False),
              _link("I3", "A", "D", False), _link("I4", "A", "B", True)),
        "B": (_link("I5", "B", "A", True), _link("I6", "B", "D", True)),
    }

    paths = evidence_paths(adjacency, "A", "D", max_depth=8, required=True)

    assert [path.link_ids for path in paths] == [("I1",), ("I2",), ("I4", "I6")]
    assert [path.required for path in paths] == [False, False, True]
    assert paths[-1].node_ids == ("A", "B", "D")
