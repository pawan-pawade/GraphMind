# GraphMind implementation status

## Phase 0 — Environment and Relate proof

**Gate passed.** Two integration tests exercised the real Relate SDK against temporary on-disk stores. A fresh Python process and the Relate CLI both reopened the closed store and retrieved the committed records.

### Environment and verified API

Ubuntu 22.04.5 LTS on WSL2 x86-64 (glibc 2.35), CPython 3.12.16, uv 0.13.13, and pytest 9.2.0. The installed `relate-db` distribution, Relate CLI, and Relate Codex skill were all version **1.6.0**. The package requires Python 3.11 or newer. Runtime and test dependencies are locked in `uv.lock`.

| SDK API | Observed behavior |
| --- | --- |
| `relate.connect(str(path), read_only=...)` | Created a directory store on first open. A read-only open in a fresh process retrieved its records. A write on a read-only connection raised `OperationalError`. |
| `Connection.execute(query, params)` | Bound named `$parameters` for node and relationship writes, snapshot-scoped reads, and `LIMIT`. The same node pair had two distinct `DEPENDS_ON` relationships with string and boolean properties. |
| Cursor iteration and `Record.to_dict()` | Returned JSON-serializable rows that preserved node fields, relationship type, and relationship properties. |
| `Connection.autocommit`, `commit()`, `rollback()` | An explicit transaction committed multiple node and relationship writes. A later unbound parameter raised `ProgrammingError` and the earlier write in that transaction was rolled back. The committed record still existed after reopen. |
| `Connection.close()` | Closed the writer before separate-process Python and CLI reads. |

The adapter follows the installed skill and the official [Relate Python client guide](https://relatedb.ai/docs/guides/embed/python/) and [API reference](https://relatedb.ai/docs/reference/api/python/).

### Commands and results

The sandboxed PyPI lookup failed with a DNS error. `uv --no-cache lock --python .venv/bin/python --no-python-downloads` succeeded with approved network access and resolved eight packages. The subsequent install used cached wheels in a fresh, separate virtual environment.

```bash
uv --no-cache lock --check --offline --python .venv/bin/python --no-python-downloads

env UV_PROJECT_ENVIRONMENT=/tmp/graphmind-phase0.fe5uwM/venv \
  uv --cache-dir /tmp/graphmind-phase0.fe5uwM/cache sync --offline --locked \
  --python .venv/bin/python --no-python-downloads

env -u VIRTUAL_ENV UV_PROJECT_ENVIRONMENT=/tmp/graphmind-phase0.fe5uwM/venv \
  uv --cache-dir /tmp/graphmind-phase0.fe5uwM/cache run --offline --locked \
  --python .venv/bin/python --no-python-downloads python -m pytest -q \
  --basetemp /tmp/graphmind-phase0.fe5uwM/pytest-final
```

Lock check passed. Clean sync built and installed `graphmind==0.1.0` with six dependencies. Full pytest run exited 0 with **2 passed in 0.09s**.

```bash
relate query 'MATCH (consumer:Application)-[edge:DEPENDS_ON]->(provider:Application {id: $provider}) RETURN consumer.id AS consumer, provider.id AS provider, edge.integration_id AS id, edge.integration_type AS type, edge.required AS required, edge.status AS status ORDER BY id LIMIT 2' \
  --database /tmp/graphmind-phase0.fe5uwM/pytest-final/test_persists_parallel_relatio0/graph \
  --read-only --param provider=A-PROVIDER --max-rows 2 --timeout 2s --mode jsonl
```

CLI exited 0. It returned `A-CONSUMER → A-PROVIDER` twice, with `I-PROBE-1` (`API`, required) and `I-PROBE-2` (`EVENT`, optional). Both were `ACTIVE`.

To recreate the proof in a regular checkout, run `uv sync --locked --python 3.12` followed by `uv run --locked python -m pytest -q`.

### Files and scope

- `pyproject.toml` and `uv.lock` define the package and pytest configuration.
- `src/graphmind/__init__.py`, `src/graphmind/graph/__init__.py`, and `src/graphmind/graph/relate.py` provide the minimal graph adapter.
- `tests/integration/test_relate_smoke.py` verifies persistence, query behavior, commit, rollback, and read-only access.
- `docs/implementation-status.md` records the gate and results.

This proof covers the storage prerequisites for FR-03 and FR-04. It uses two synthetic applications and a dedicated directory per test. It verifies an orderly close and reopen on Linux x86-64 with a single writer. Relate connections are thread-affine.

**Next phase.** Phase 1 will validate and ingest the full baseline, establish snapshot identity and idempotence, and verify AC-01 and AC-02 against Relate.

## Phase 1 — Metadata and graph ingestion

**Gate passed for AC-01 and AC-02 (FR-01 through FR-04).** The validated `baseline-v1` snapshot is available locally at `storage/graphmind`. This directory is ignored by Git and can be recreated from `data/manifest.json`.

| Acceptance | Observed result |
| --- | --- |
| AC-01 | Validated all 13 file counts and SHA-256 digests and parsed 203 records. Tests rejected invalid JSON, bad digests and record counts, duplicate IDs and mapping tuples, dangling references, negative costs, invalid enums and dates, and malformed paths with file and applicable record context. |
| AC-02 | Relate queried 144 nodes, 306 relationships, 42 integrations, 41 active integrations, and 39 active required integrations. Re-ingestion returned `created: false` with identical counts. A fresh process reopened `baseline-v1` and returned the same results. A forced endpoint failure rolled back the entire projection. |

The graph stores facts by snapshot ID, with the original normalized record and evidence reference on every node and relationship. Source attributes outside the declared schema are rejected. Known unknowns, including nullable costs and `UNKNOWN` control status, are accepted. Relate stores numeric properties as signed 64-bit integers. The snapshot record stores the current marker and the digest of the normalized manifest. Publishing the initial snapshot and its projection uses a single verified Relate transaction. [Relate Python client guide](https://relatedb.ai/docs/guides/embed/python/)

### Commands and results

The offline resolver lacked registry metadata for the updated lock. The following lock command succeeded using approved PyPI access and resolved 13 packages. The clean sync used cached wheels and installed 12 packages on Ubuntu 22.04.5 LTS under WSL2, with Python 3.12.16, Pydantic 2.14.4, Relate 1.6.0, and pytest 9.2.0.

```bash
uv --no-cache lock --python .venv/bin/python --no-python-downloads
uv --no-cache lock --check --offline --python .venv/bin/python --no-python-downloads

phase1_dir=/tmp/graphmind-phase1.b9Lp96
env -u VIRTUAL_ENV UV_PROJECT_ENVIRONMENT="$phase1_dir/venv" \
  uv --cache-dir "$phase1_dir/cache" sync --offline --locked \
  --python .venv/bin/python --no-python-downloads

env -u VIRTUAL_ENV UV_PROJECT_ENVIRONMENT="$phase1_dir/venv" \
  uv --cache-dir "$phase1_dir/cache" run --offline --locked \
  --python .venv/bin/python --no-python-downloads python -m pytest -q
```

The lock check passed. The full suite exited 0 with **32 passed in 0.83s**, including both Phase 0 tests. The following installed CLI commands also exited 0, in the order shown.

```bash
graphmind_cli=/tmp/graphmind-phase1.b9Lp96/venv/bin/graphmind
"$graphmind_cli" validate --manifest data/manifest.json
time -p "$graphmind_cli" ingest --manifest data/manifest.json --store storage/graphmind
time -p "$graphmind_cli" health --store storage/graphmind --snapshot baseline-v1
time -p "$graphmind_cli" ingest --manifest data/manifest.json --store storage/graphmind
```

Initial ingestion took **0.19s**, read-only reopen and health took **0.11s**, and repeated ingestion took **0.12s**. These are single wall-clock measurements including CLI startup on an Intel Core i9-13900HX with 32 logical CPUs and about 31 GiB visible to WSL2. Dependency installation is excluded.

```bash
relate query 'MATCH (:Application {id: $consumer, snapshot_id: $snapshot})-[d:DEPENDS_ON {snapshot_id: $snapshot}]->(:Application {id: $provider, snapshot_id: $snapshot}) RETURN d.integration_id AS integration, d.status AS status, d.required AS required, d.evidence_id AS evidence ORDER BY integration LIMIT 2' \
  --database storage/graphmind --read-only --param consumer=A04 --param provider=A05 \
  --param snapshot=baseline-v1 --max-rows 2 --timeout 2s --mode jsonl
```

The Relate CLI exited 0 and returned both active required edges, `I011` and `I039`, with their separate evidence IDs.

### Files and scope

- `pyproject.toml` and `uv.lock` add Pydantic and the `graphmind` command. In a regular checkout, use `uv sync --locked --python 3.12` and invoke the commands above with `uv run --locked graphmind`.
- `src/graphmind/cli.py`, `src/graphmind/models/{__init__,source}.py`, and `src/graphmind/ingestion/{__init__,validation,projection,baseline}.py` implement manifest validation, graph projection, and CLI entry points.
- `src/graphmind/graph/relate.py` exposes the backend identity, and `src/graphmind/graph/snapshots.py` implements publication, selection, and graph counts.
- `tests/unit/test_source_validation.py` and `tests/integration/test_baseline_ingestion.py` cover validation and real Relate persistence. `docs/implementation-status.md` records the gate. `storage/graphmind` contains the generated local baseline.

Phase 1 publishes one baseline per store. The health command selects the current or an explicitly named snapshot for inspection. The benchmark covers ingestion and reopen on this host.

**Next phase after approval.** Phase 2 adds graph-backed entity resolution and dependency and impact services and verifies AC-03 through AC-07.

## Phase 2 — Dependency and impact services

**Gate passed for AC-03 through AC-07 (FR-05 through FR-09 and FR-21 truncation and coverage reporting).** The CLI opened the existing `baseline-v1` store at `storage/graphmind` in read-only mode using Relate 1.6.0. The source datasets and golden fixtures were preserved.

| Acceptance | Observed result |
| --- | --- |
| AC-03 | `A05`, `MDM`, and `Customer Master` resolved to A05. `Legacy` returned A03, A12, and A18 as choices. An unknown name requested clarification. A05 context identified owner O02 and resource R01. |
| AC-04 | A05 matched exact golden direct, required, optional, and minimum-hop results. A04 appeared once with both I011 and I039. The A01 and A14 evidence paths and all six required affected processes were verified. |
| AC-05 | R01 matched all 12 required applications, with A04 and A05 direct. Paths began with AR001 or AR002 and included process and owner evidence. |
| AC-06 | A11 matched 10 required applications and A08 as potential-only. A02 retained its one-hop optional path and a longer required path. I041 appeared in the explicit A03 history view and was excluded from current impact. |
| AC-07 | The cycle fixture terminated with A05 excluded and the cycle flagged. Baseline convergence and parallel integrations produced no cycle flag. Depth 1 and simulated application and edge caps reported partial results. Missing and partial coverage produced IMP-04. |

All six golden cases also matched exact application IDs and minimum hops against Relate. Traversal uses parameterized neighbor queries and enforces depth 1–8, at most 1,000 visited applications and 2,000 traversed links, and up to three loopless evidence paths per application. Path selection retains a required witness whenever the traversal finds one. Findings and path classifications are scoped to the selected snapshot and observed limits. [Relate parameter guide](https://relatedb.ai/docs/guides/cypher/parameters/)

### Commands and results

```bash
phase1_dir=/tmp/graphmind-phase1.b9Lp96
env -u VIRTUAL_ENV UV_PROJECT_ENVIRONMENT="$phase1_dir/venv" \
  uv --cache-dir "$phase1_dir/cache" run --offline --locked \
  --python .venv/bin/python --no-python-downloads python -m pytest -q
```

The full suite exited 0 with **51 passed in 1.72s**. The installed CLI also exited 0 for the following commands against the persistent store.

```bash
graphmind_cli=/tmp/graphmind-phase1.b9Lp96/venv/bin/graphmind
"$graphmind_cli" resolve MDM --store storage/graphmind --snapshot baseline-v1
"$graphmind_cli" resolve Legacy --store storage/graphmind --snapshot baseline-v1
"$graphmind_cli" context A03 --include-inactive --store storage/graphmind --snapshot baseline-v1
"$graphmind_cli" dependencies A01 --direction providers --store storage/graphmind --snapshot baseline-v1
for entity in A05 R01 A11 A03 A12 A17; do
  "$graphmind_cli" impact "$entity" --store storage/graphmind --snapshot baseline-v1
done
"$graphmind_cli" impact A05 --depth 1 --store storage/graphmind --snapshot baseline-v1
"$graphmind_cli" health --store storage/graphmind --snapshot baseline-v1
```

Full-depth impact CLI calls took **0.142–0.151s** on the Phase 1 host, including startup and JSON output. A05 at depth 1 reported four required downstream applications and a partial result. The final health check returned 144 nodes and 306 relationships.

### Files and scope

- `src/graphmind/models/analysis.py` and `src/graphmind/graph/queries.py` define the typed analysis contracts and snapshot-scoped Relate reads.
- `src/graphmind/services/{__init__,analysis,context,traversal}.py` implement entity resolution, reachability, evidence paths, affected business context, and impact findings.
- `src/graphmind/cli.py` exposes `resolve`, `context`, `dependencies`, and `impact`. Use `uv run --locked graphmind` in a regular checkout.
- `tests/integration/test_impact_analysis.py`, `tests/unit/test_evidence_paths.py`, and `docs/implementation-status.md` cover the acceptance results and record the gate.

Analysis results are generated on demand. Historical integration inspection is scoped to records available in the selected snapshot. Cycle and coverage tests ingest isolated source copies into separate temporary stores.

**Next phase after approval.** Phase 3 implements deterministic consolidation and retirement assessments and verifies AC-08 through AC-14.

## Phase 3 — Consolidation and retirement

**Gate passed for AC-08 through AC-14 (FR-10 through FR-14 and FR-21 evidence reporting).** The CLI queried `baseline-v1` at `storage/graphmind` with Relate 1.6.0 in read-only mode. The source datasets and golden fixtures were preserved.

| Acceptance | Observed result |
| --- | --- |
| AC-08 | Ranked A12 → A11 (100.0%), A18 → A19 (100.0%), and A03 → A04 (62.5%), with identical directional coverage percentages. Active primary mappings supplied the scores and stable application IDs resolved the tie. |
| AC-09 | A03 → A04 was `BLOCKED` by K03 and C02/branch_records. Lookup evidence verified both gaps. Net annual savings were USD 170,000 and estimated payback was 21.2 months. |
| AC-10 | A12 → A11 was `CONDITIONAL`. Its plan included I010, I037, S007, and S012 with accountable teams and unverified remaps, plus consent verification, cutover, rollback, and human approval. Estimated net annual savings were USD 70,000 and payback was 10.3 months. |
| AC-11 | A18 → A19 was `READY_FOR_PLANNING`, with S014 recorded as an optional advisory. Estimated net annual savings were USD 65,000 and payback was 7.4 months. Human approval remained a prerequisite to execution. |
| AC-12 | Direct retirement was `BLOCKED` for A03 and A12, and `REVIEW_REQUIRED` for A18. Exact dependency, process, mandatory capability, and scoped control results matched the golden fixture. |
| AC-13 | Missing migration options, unknown fit or disposition, failed fit, null costs, and nonpositive savings produced the specified decisions or unavailable metrics. The suite also checked zero costs, missing owners, ineligible pairs, and capped impact. |
| AC-14 | Incomplete control coverage suppressed unsupported control-absence blockers. Exact-scope mismatches and noncompliant assignments blocked when covered. An independent known blocker retained precedence. Unknown capability coverage produced partial rankings and withheld absence-based capability blockers. |

The rule registry records version `1.0`. Absence-based findings include the checked graph relationship, filters, match count, and available coverage evidence. Financial arithmetic uses Decimal. The CLI encodes fractional values as exact decimal strings and whole USD amounts as integers.

### Commands and results

```bash
phase1_dir=/tmp/graphmind-phase1.b9Lp96
env -u VIRTUAL_ENV UV_PROJECT_ENVIRONMENT="$phase1_dir/venv" \
  uv --cache-dir "$phase1_dir/cache" run --offline --locked \
  --python .venv/bin/python --no-python-downloads python -m pytest -q
```

The full suite exited 0 with **85 passed in 4.37s**. The installed CLI exited 0 for all of the following commands against the persistent store.

```bash
graphmind_cli=/tmp/graphmind-phase1.b9Lp96/venv/bin/graphmind
"$graphmind_cli" candidates --store storage/graphmind --snapshot baseline-v1
"$graphmind_cli" consolidate A03 A04 --store storage/graphmind --snapshot baseline-v1
"$graphmind_cli" consolidate A12 A11 --store storage/graphmind --snapshot baseline-v1
"$graphmind_cli" consolidate A18 A19 --store storage/graphmind --snapshot baseline-v1
for entity in A03 A12 A18; do
  "$graphmind_cli" retire-assessment "$entity" --store storage/graphmind --snapshot baseline-v1
done
"$graphmind_cli" health --store storage/graphmind --snapshot baseline-v1
```

Decision commands took **0.154–0.159s** including startup and JSON output on the Phase 1 host. The final health check returned 144 nodes and 306 relationships.

### Files and scope

- `src/graphmind/models/{analysis,decisions}.py` define typed decision results and evidence checks. `src/graphmind/graph/queries.py` provides snapshot-scoped reads for primary mappings, migration options, and integration owners.
- `src/graphmind/services/{analysis,coverage,decision_math,decision_rules,decisions,migration,rules}.py` implement shared coverage checks, versioned rules, ranking, estimates, assessments, and migration plans.
- `src/graphmind/cli.py` exposes `candidates`, `consolidate`, and `retire-assessment`. `tests/integration/test_portfolio_decisions.py` covers golden results and isolated negative cases against Relate. `docs/implementation-status.md` records the gate.

Assessments are generated on demand for one pair or application at a time. Economics assume full source retirement and incremental target cost. Plans identify actions for human review and preserve their evidence and recorded approval state.

**Next phase after approval.** Phase 4 adds bounded agent orchestration and assessment history and verifies AC-15 through AC-18.
