import json
import subprocess
import sys
from pathlib import Path

import pytest
import relate

from graphmind.graph.relate import RelateGraph


CREATE_APPLICATION = """
CREATE (:Application {id: $id, name: $name, snapshot_id: $snapshot})
"""
CREATE_DEPENDENCY = """
MATCH (consumer:Application {id: $consumer, snapshot_id: $snapshot}),
      (provider:Application {id: $provider, snapshot_id: $snapshot})
CREATE (consumer)-[:DEPENDS_ON {
    integration_id: $integration_id, integration_type: $integration_type,
    required: $required, status: $status, snapshot_id: $snapshot
}]->(provider)
"""
READ_DEPENDENCIES = """
MATCH (provider:Application {id: $provider, snapshot_id: $snapshot})
      <-[dependency:DEPENDS_ON {snapshot_id: $snapshot}]-
      (consumer:Application {snapshot_id: $snapshot})
RETURN consumer.id AS consumer_id, provider.id AS provider_id,
       consumer.name AS consumer_name, provider.name AS provider_name,
       dependency AS dependency
ORDER BY dependency.integration_id
LIMIT $limit
"""
READ_APPLICATIONS = """
MATCH (application:Application {snapshot_id: $snapshot})
RETURN application.id AS id, application.name AS name
ORDER BY id LIMIT $limit
"""
SNAPSHOT = "phase-0-probe"


def test_persists_parallel_relationships_across_processes(tmp_path: Path) -> None:
    store = tmp_path / "graph"
    consumer_name = "Architect's portal"
    relationships = [
        {"integration_id": "I-PROBE-1", "integration_type": "API", "required": True},
        {"integration_id": "I-PROBE-2", "integration_type": "EVENT", "required": False},
    ]
    query_parameters = {"provider": "A-PROVIDER", "snapshot": SNAPSHOT, "limit": 2}

    assert not store.exists()
    with RelateGraph(store) as graph:
        with graph.transaction():
            graph.execute(
                CREATE_APPLICATION,
                {"id": "A-CONSUMER", "name": consumer_name, "snapshot": SNAPSHOT},
            )
            graph.execute(
                CREATE_APPLICATION,
                {"id": "A-PROVIDER", "name": "Synthetic provider", "snapshot": SNAPSHOT},
            )
            for relationship in relationships:
                graph.execute(
                    CREATE_DEPENDENCY,
                    {
                        "consumer": "A-CONSUMER",
                        "provider": "A-PROVIDER",
                        "status": "ACTIVE",
                        "snapshot": SNAPSHOT,
                        **relationship,
                    },
                )
        assert len(graph.execute(READ_DEPENDENCIES, {**query_parameters, "limit": 1})) == 1

    assert store.is_dir()
    reader = """
import json
import sys
from pathlib import Path
from graphmind.graph.relate import RelateGraph

with RelateGraph(Path(sys.argv[1]), read_only=True) as graph:
    print(json.dumps(graph.execute(sys.argv[2], json.loads(sys.argv[3]))))
"""
    result = subprocess.run(
        [sys.executable, "-c", reader, str(store), READ_DEPENDENCIES, json.dumps(query_parameters)],
        check=True,
        capture_output=True,
        text=True,
        timeout=10,
    )
    rows = json.loads(result.stdout)

    assert len(rows) == 2
    for row, relationship in zip(rows, relationships, strict=True):
        assert row["consumer_id"] == "A-CONSUMER"
        assert row["provider_id"] == "A-PROVIDER"
        assert row["consumer_name"] == consumer_name
        assert row["provider_name"] == "Synthetic provider"
        assert row["dependency"]["type"] == "DEPENDS_ON"
        assert row["dependency"]["properties"] == {
            **relationship,
            "status": "ACTIVE",
            "snapshot_id": SNAPSHOT,
        }


def test_failed_transaction_rolls_back_before_reopen(tmp_path: Path) -> None:
    store = tmp_path / "graph"
    committed = {"id": "A-COMMITTED", "name": "Committed"}
    read_parameters = {"snapshot": SNAPSHOT, "limit": 5}

    with RelateGraph(store) as graph:
        with graph.transaction():
            graph.execute(CREATE_APPLICATION, {**committed, "snapshot": SNAPSHOT})

        with pytest.raises(relate.ProgrammingError) as error:
            with graph.transaction():
                graph.execute(
                    CREATE_APPLICATION,
                    {"id": "A-ROLLBACK", "name": "Pending", "snapshot": SNAPSHOT},
                )
                assert len(graph.execute(READ_APPLICATIONS, read_parameters)) == 2
                graph.execute(CREATE_APPLICATION, {"snapshot": SNAPSHOT})

        assert error.value.neo4j_code == "Neo.ClientError.Statement.ParameterMissing"
        assert graph.execute(READ_APPLICATIONS, read_parameters) == [committed]

    with RelateGraph(store, read_only=True) as graph:
        with pytest.raises(relate.OperationalError, match="WriteOnReadOnlyAccessDatabase"):
            graph.execute(
                CREATE_APPLICATION,
                {"id": "A-REFUSED", "name": "Read-only write", "snapshot": SNAPSHOT},
            )
        assert graph.execute(READ_APPLICATIONS, read_parameters) == [committed]
