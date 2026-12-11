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

## Phase 4 — Agent orchestration and assessment history

**AC-15, AC-16, and AC-18 passed. AC-17 remains unverified.** The environment had no configured provider key and model, so the live provider was not called. Provider-stub and HTTP transport tests exercised the configured path locally.

| Acceptance | Observed result |
| --- | --- |
| AC-15 | The offline SMS question ran six pinned Relate tools and returned the exact structured assessment, including `CONDITIONAL`, USD 70,000 estimated annual savings, and 10.3 months payback. Ambiguous and unknown entities required clarification. A saved clarification accepted one reply. |
| AC-16 | Disallowed tools, extra arguments, snapshot mismatches, invalid references, and oversized plans were rejected before execution. Invented citations, conflicting decisions, and unsupported model prose fell back to the deterministic answer. A model timeout and write requests left assessment history and source facts untouched. |
| AC-17 | **Unverified.** The adapter supports a configured Chat Completions provider, with up to two calls and a 30-second deadline per call. A stub completed both validated calls. The no-key CLI run performed zero model calls and was labeled `OFFLINE`. |
| AC-18 | Reopened immutable assessments with exact inputs, rule version, trace, results, and evidence. A test-only CH001 snapshot changed the SMS impact from six to five while the original `baseline-v1` result and graph links remained intact. |

Agent tools use a read-only Relate connection. A separate application-owned transaction creates the assessment and snapshot and target links after validation. To satisfy AC-16, rejected requests and invalid or timed-out provider turns return without saving. Successful offline runs and validated model runs are saved. Structured CLI analyses can be saved with `--save`. Business projection counts exclude derived assessment nodes and relationships. The model selects and orders allowed facts. The application renders the claims and values from deterministic tool results. [Relate Python client](https://relatedb.ai/docs/guides/embed/python/) · [Chat Completions API](https://developers.openai.com/api/reference/resources/chat)

### Commands and results

```bash
phase1_dir=/tmp/graphmind-phase1.b9Lp96
env -u VIRTUAL_ENV UV_PROJECT_ENVIRONMENT="$phase1_dir/venv" \
  uv --cache-dir "$phase1_dir/cache" run --offline --locked \
  --python .venv/bin/python --no-python-downloads python -m pytest -q
```

The full suite exited 0 with **107 passed in 8.18s**. The installed CLI also exited 0 for the following commands against a separate persistent demo store.

```bash
graphmind_cli=/tmp/graphmind-phase1.b9Lp96/venv/bin/graphmind
demo_store=/tmp/graphmind-phase4-demo.CAYGHd/graph
"$graphmind_cli" ingest --manifest data/manifest.json --store "$demo_store"
"$graphmind_cli" ask 'Can we replace Legacy SMS Gateway with Notification Service, what breaks and what do we save?' \
  --mode OFFLINE --snapshot baseline-v1 --store "$demo_store"
"$graphmind_cli" ask 'Impact of Customer MDM' --mode LLM --snapshot baseline-v1 --store "$demo_store"
"$graphmind_cli" history --snapshot baseline-v1 --store "$demo_store"
"$graphmind_cli" assessment 400ad964-e075-4a93-8d36-5509caee6214 --store "$demo_store"
"$graphmind_cli" health --store "$demo_store"
```

The SMS command took **0.237s** including startup and JSON output. The MDM command returned 11 required impacts in offline fallback. History reopened both saved entries, and health reported the original 144 business nodes and 306 business relationships.

### Files and scope

- `src/graphmind/agent/{__init__,planner,provider,tools,render,orchestrator}.py` and `src/graphmind/models/agent.py` define bounded plans, typed tools, the provider adapter, and evidence-linked explanations.
- `src/graphmind/graph/{assessments,queries,snapshots}.py` and `src/graphmind/models/serialization.py` provide immutable history, evidence lookup, and business counts. `src/graphmind/cli.py` adds `ask`, `history`, `assessment`, and structured `--save`.
- `tests/integration/test_agent_history.py` and `tests/unit/test_agent_provider.py` cover execution and persistence. `docs/implementation-status.md` records the observed results. Source datasets and golden fixtures were preserved.

Configured LLM mode reads `GRAPHMIND_LLM_API_KEY`, `GRAPHMIND_LLM_MODEL`, and optionally `GRAPHMIND_LLM_BASE_URL`. The adapter also recognizes `OPENAI_API_KEY`, `OPENAI_MODEL`, and `OPENAI_BASE_URL`. The model must support Chat Completions JSON-object responses. Offline routing covers the documented prompt patterns. A clarification reply resumes locally on the original snapshot and counts against the original tool budget.

**Next phase after approval.** Phase 5 implements the controlled update and Streamlit workspace. Live-provider verification remains open under AC-17.

## Phase 5 — Controlled updates and Streamlit workspace

**AC-19 through AC-22 passed** on Relate 1.6.0 and Streamlit 1.68.0. The full regression suite passed. AC-17 still requires live-provider verification. Source datasets and golden fixtures were preserved.

| Acceptance | Observed result |
| --- | --- |
| AC-19 | CH001 published `after-ch001` with 145 nodes, 310 relationships, and 41 active integrations. A12 required impact fell from six applications to five, with A20 removed. S007 and S012 remained required. Consolidation remained `CONDITIONAL` and retirement remained `BLOCKED`. Invalid, stale, and conflicting batches preserved the current snapshot. Replay was idempotent, a forced failure rolled back the projection and pointer, and reopen preserved the result and original assessment. |
| AC-20 | Streamlit AppTest exercised Portfolio, Graph explorer, Impact, Consolidation, Retirement, Agent, and Data & history against Relate. It verified direction, highlighted paths, inactive-link evidence, synthetic data and mode labels, comparison across snapshots, explicit confirmation, and historical assessment display. The installed launcher returned HTTP 200 for the workspace and health endpoint. Its ownership lease excluded independent CLI writers until shutdown. |
| AC-21 | Initial ingestion took 0.255s and health reopened the baseline in 0.159s and the changed snapshot in 0.160s. Measured impact, consolidation, and retirement commands took 0.166–0.171s. The offline question took 0.213s. Tests enforced traversal depth, application, edge and evidence-path caps, the 100-node explorer display cap, and the agent call cap. No measured performance target was missed. |
| AC-22 | Regression tests rejected paths that escape the source directory, unsupported operations, raw Cypher and tool injection. A hostile migration note stayed out of provider input and left graph facts untouched. The common-format credential scan found no matches in the 84 tracked or non-ignored files checked. |

The update service reconstructs a validated source snapshot from persisted records. It publishes the child graph and current pointer in one Relate transaction. Changed integrations cite the change file and the integration ID from the operation. The child snapshot records the synthetic-delta coverage assumption. Reset changes the current selection to the original baseline and preserves history. A confirmed reapply from baseline can reselect an already published identical child. [Relate Python client](https://relatedb.ai/docs/guides/embed/python/)

### Commands and results

```bash
phase5_dir=/tmp/graphmind-phase5.M8grVa
uv --no-cache lock --python .venv/bin/python --no-python-downloads
env -u VIRTUAL_ENV UV_PROJECT_ENVIRONMENT="$phase5_dir/venv" \
  uv --cache-dir "$phase5_dir/cache" sync --locked --python .venv/bin/python --no-python-downloads
uv --no-cache lock --check --offline --python .venv/bin/python --no-python-downloads

env -u VIRTUAL_ENV UV_PROJECT_ENVIRONMENT="$phase5_dir/venv" \
  uv --cache-dir "$phase5_dir/cache" run --offline --locked \
  --python .venv/bin/python --no-python-downloads python -m pytest -q
```

Clean sync installed 44 packages. The full suite exited 0 with **117 passed in 15.16s**. The measurements are single command wall times on Ubuntu 22.04.5 under WSL2, CPython 3.12.16, Intel Core i9-13900HX, 32 logical CPUs, and about 31 GiB visible memory. Timings include CLI startup and output and exclude dependency installation. The setup required approved network access for locked package metadata and wheels. The local HTTP smoke check required approval after the sandbox blocked the loopback listener.

```bash
graphmind_cli=/tmp/graphmind-phase5.M8grVa/venv/bin/graphmind
demo_store=/tmp/graphmind-phase5-demo.odDmcy/graph
"$graphmind_cli" ingest --manifest data/manifest.json --store "$demo_store"
"$graphmind_cli" health --store "$demo_store"
"$graphmind_cli" impact A12 --store "$demo_store"
"$graphmind_cli" ask 'Can we replace Legacy SMS Gateway with Notification Service, what breaks and what do we save?' --store "$demo_store"
"$graphmind_cli" apply-change tests/fixtures/invalid_change.json --store "$demo_store"
"$graphmind_cli" apply-change tests/fixtures/integration_change.json --store "$demo_store"
"$graphmind_cli" impact A12 --store "$demo_store"
"$graphmind_cli" consolidate A12 A11 --store "$demo_store"
"$graphmind_cli" retire-assessment A12 --store "$demo_store"
"$graphmind_cli" health --store "$demo_store"
"$graphmind_cli" assessment dbc990d7-cf73-4331-a53d-24f156109641 --store "$demo_store"
"$graphmind_cli" ui --store "$demo_store" --port 8765
```

The invalid batch returned `DANGLING_REFERENCE`. The valid batch took 0.381s. With the workspace running, `reset-demo --confirm --store "$demo_store"` returned `STORE_OWNED`. After shutdown the same command succeeded, and health returned the original business counts. In a regular checkout the workspace entry point is `uv run --locked graphmind ui --store storage/graphmind`. It binds to `127.0.0.1`. [Streamlit AppTest](https://docs.streamlit.io/develop/api-reference/app-testing/st.testing.v1.apptest) · [Streamlit Graphviz chart](https://docs.streamlit.io/develop/api-reference/charts/st.graphviz_chart)

### Files and scope

- `src/graphmind/models/changes.py`, `src/graphmind/ingestion/{changes,projection,validation}.py`, and `src/graphmind/graph/snapshots.py` validate changes, preserve provenance, and publish versioned context.
- `src/graphmind/graph/{ownership,queries}.py` and `src/graphmind/cli.py` provide the store lease, portfolio and explorer reads, and the `apply-change`, `reset-demo`, and `ui` commands.
- `src/graphmind/ui/{__init__,app,network}.py` implement the workspaces, bounded diagram, and tabular fallback. `pyproject.toml` and `uv.lock` pin Streamlit.
- `tests/integration/{test_controlled_changes,test_streamlit_workspace}.py`, `tests/unit/test_network_display.py`, and `docs/implementation-status.md` cover and record the gate.

The workspace is local and uses the synthetic fixtures supplied in the checkout. Graph display is limited to 100 nodes and 300 edges. Inactive integrations are shown as direct history links. Coverage for child snapshots depends on the recorded synthetic-delta assumption.

**Next phase after approval.** Phase 6 covers packaging and demo verification. AC-17 remains open until configured live-provider execution is verified.

## Phase 6 — Packaging and demo

**Gate passed.** All P0 acceptance cases, AC-01 through AC-22, passed. GraphMind 0.1.0 installed as a non-editable package from a clean copy of the checkout using the locked dependencies. The verified environment was CPython 3.12.16 on Linux x86-64 under WSL2, uv 0.13.13, Relate SDK and CLI 1.6.0, Pydantic 2.14.4, Streamlit 1.68.0, and pytest 9.2.0.

| Acceptance | Observed result |
| --- | --- |
| AC-01–03 | Validated 203 records across 13 source datasets, exercised invalid inputs and entity resolution, and ingested the baseline into Relate. A fresh process reopened 144 nodes, 306 relationships, and 41 active integrations. The standalone Relate CLI counted 20 baseline applications. |
| AC-04–07 | The Relate demo found 11 required applications for Customer MDM, 12 for Customer PostgreSQL, and 10 required plus 1 potential for Notification Service. Regression tests verified exact paths, parallel integrations, inactive links, cycles, and depth truncation. |
| AC-08–14 | Actual queries ranked A12 → A11, A18 → A19, and A03 → A04 in that order. The three decisions were `CONDITIONAL`, `READY_FOR_PLANNING`, and `BLOCKED` respectively. Tests verified exact financial and evidence fields, retirement decisions, and incomplete-input behavior. |
| AC-15–16 | The offline SMS prompt completed with six trace entries and a saved assessment. Regression tests covered clarification, rejected tools, invalid citations, and conflicting model decisions. |
| AC-17 | Gemini `gemini-3.1-flash-lite` completed the live SMS prompt with two model responses, six tools, and no fallback. The reopened assessment matched the structured Relate decision `CONDITIONAL` and the $70,000 estimated net annual savings, with 12 valid explanation citations. A separate MDM turn also completed in live mode with 11 required downstream applications. |
| AC-18–19 | CH_BAD returned `DANGLING_REFERENCE` and preserved baseline health. CH001 created `after-ch001` with 145 nodes and 310 relationships, removed A20 from the required SMS impact set, and kept retirement `BLOCKED`. Independent Relate queries showed I037 inactive and I043 active. The saved assessment reopened with its original baseline result and rule version. |
| AC-20–22 | The regression suite exercised all seven Streamlit workspaces, explicit confirmations, graph and agent bounds, path rejection, and tool allowlisting. The installed launcher returned HTTP 200 at `/` and `/_stcore/health`. Prior AC-21 timing measurements are recorded above. A credential-format scan found no matches across 87 tracked or nonignored files. |

The original local model `gemini-3.8-flash` was listed by Gemini but timed out during planning. The live verification used `gemini-3.1-flash-lite` with the same configured key and endpoint. One Flash-Lite MDM explanation call returned `PROVIDER_UNAVAILABLE`. A retry completed planning and explanation. The recording plan uses deterministic offline mode for the MDM shot and the verified live configuration for the SMS shot. The ignored local configuration file was left as supplied. [Gemini OpenAI compatibility](https://ai.google.dev/gemini-api/docs/openai)

### Commands and results

The checkout and cache below were isolated under `/tmp`. The checkout excluded the original environment, credentials, and local graph. The clean install used a copy of the existing uv dependency cache and built GraphMind into the new environment’s `site-packages`.

```bash
# From the project checkout
uv --no-cache lock --check --offline --python .venv/bin/python --no-python-downloads
env PYTHONPATH=src .venv/bin/python -m pytest -q

# From /tmp/graphmind-phase6.Sdb1J7/checkout
phase6_dir=/tmp/graphmind-phase6.Sdb1J7
python_bin=/home/atlas/projects/graphmind/.venv/bin/python
demo_store="$phase6_dir/demo-store"
env -u VIRTUAL_ENV uv --cache-dir "$phase6_dir/cache" sync --offline --locked \
  --no-editable --python "$python_bin" --no-python-downloads
env -u VIRTUAL_ENV uv --cache-dir "$phase6_dir/cache" run --offline --locked \
  --no-editable --python "$python_bin" --no-python-downloads python -m pytest -q
env -u VIRTUAL_ENV uv --cache-dir "$phase6_dir/cache" run --offline --locked \
  --no-editable --python "$python_bin" --no-python-downloads python scripts/demo.py --store "$demo_store"
.venv/bin/graphmind health --store "$demo_store"
.venv/bin/graphmind health --store "$demo_store" --snapshot baseline-v1
relate query 'MATCH (a:Application {snapshot_id: $snapshot}) RETURN count(a) AS applications' \
  --database "$demo_store" --read-only --param snapshot=baseline-v1 --mode jsonl --max-rows 1 --timeout 2s
relate query 'MATCH (consumer:Application)-[r:DEPENDS_ON {snapshot_id: $snapshot}]->(provider:Application) WHERE r.integration_id IN [$old, $replacement] RETURN consumer.id AS consumer, provider.id AS provider, r.integration_id AS integration, r.status AS status ORDER BY integration' \
  --database "$demo_store" --read-only --param snapshot=after-ch001 --param old=I037 --param replacement=I043 \
  --mode jsonl --max-rows 2 --timeout 2s
```

The lockfile check succeeded and the clean install installed 44 packages. The original environment returned **117 passed in 31.42s**. The clean environment returned **117 passed in 31.24s**. The demo exited 0. Its A12 required impact fell from six applications to five. With `UV_OFFLINE=1` and `UV_CACHE_DIR` set to the copied cache, the README commands `uv sync --locked --python 3.12` and `uv run --locked graphmind validate`, `ingest`, and `health` also succeeded. This run created and reopened the clean checkout’s default `storage/graphmind` store.

The temporary harnesses invoked the real provider and local workspace with the following commands. The provider harness exported the three GraphMind settings to its own process. The workspace harness started the packaged `graphmind ui --store /tmp/graphmind-phase6.Sdb1J7/demo-store --port 8766`, checked both HTTP endpoints, and stopped the process.

```bash
phase6_dir=/tmp/graphmind-phase6.Sdb1J7
env PYTHONPATH=src .venv/bin/python "$phase6_dir/live_provider.py"
env PYTHONPATH=src .venv/bin/python "$phase6_dir/live_provider.py" gemini-3.1-flash-lite
.venv/bin/python "$phase6_dir/recording_question.py"
env PYTHONPATH=src .venv/bin/python "$phase6_dir/live_mdm.py" gemini-3.1-flash-lite
.venv/bin/python "$phase6_dir/check_ui.py"
"$phase6_dir/checkout/.venv/bin/graphmind" assessment 08c8b953-37dc-40c1-8e2a-ec539976bd47 --store "$phase6_dir/live-graph"
git diff --check
git diff --exit-code -- data tests/fixtures
```

### Files and scope

- Updated `README.md` with install and test commands, synthetic provenance, graph inspection, live configuration, and limits.
- Added `scripts/demo.py`, `docs/demo.md`, and `docs/submission-checklist.md` for the executable demo, recording, and submission handoff.
- Updated `docs/implementation-status.md` with this gate. Source datasets, golden fixtures, application modules, and dependency pins were preserved.

Phase 6 is the final planned MVP phase. Provider availability is external to the local graph and can trigger the labeled offline fallback. The repository publication, demo recording, and submission are owner tasks. [Official submission rules](https://relate.devpost.com/rules)
