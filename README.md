# GraphMind

GraphMind is a local Enterprise Application Intelligence Agent. It runs embedded **Relate in directory mode** to answer application and infrastructure outage questions, rank consolidation candidates, and assess retirement risk. Each result ties decisions to a snapshot, source records, and deterministic rules. The Streamlit workspace and CLI use the same services. [Relate Python SDK](https://relatedb.ai/docs/guides/embed/python/)

## Setup

From the repository root, use Python 3.11 or newer and `uv`. The tested Linux setup uses Python 3.12.16, uv 0.13.13, Relate SDK and CLI 1.6.0, Pydantic 2.14.4, Streamlit 1.68.0, and pytest 9.2.0. `uv` installs the Python SDK from the lockfile. Install the separate Relate CLI if you want to inspect the store directly. [uv installation](https://docs.astral.sh/uv/getting-started/installation/) · [Relate installation](https://relatedb.ai/docs/get-started/install)

```bash
uv sync --locked --python 3.12
uv run --locked graphmind validate
uv run --locked graphmind ingest
uv run --locked graphmind health
uv run --locked graphmind ui
```

Open `http://127.0.0.1:8501`. The workspace includes Portfolio, Graph explorer, Impact, Consolidation, Retirement, Agent, and Data & history. GraphMind uses one owning process for writes. Stop the workspace with Ctrl-C before running CLI commands that save assessments or publish changes against the same store.

## Run the demo

The script builds a fresh store, executes the baseline scenarios against Relate, saves the SMS assessment, rejects CH_BAD, applies CH001, and reopens both snapshots and the original assessment. By default it creates a unique directory under `storage/`. To choose the path, pass `--store` with a directory that does not yet exist.

```bash
uv run --locked python scripts/demo.py
uv run --locked python -m pytest -q
```

The storyboard covers a 115-second recording and the checklist covers the public handoff. [Storyboard](docs/demo.md) · [Submission checklist](docs/submission-checklist.md)

### Try individual commands

```bash
uv run --locked graphmind impact A05
uv run --locked graphmind impact R01
uv run --locked graphmind candidates
uv run --locked graphmind consolidate A03 A04
uv run --locked graphmind consolidate A12 A11
uv run --locked graphmind consolidate A18 A19
uv run --locked graphmind retire-assessment A12
uv run --locked graphmind ask 'Can we replace Legacy SMS Gateway with Notification Service, what breaks and what do we save?'
uv run --locked graphmind history
```

Other sample questions include “Impact of Customer MDM”, “Impact of Customer PostgreSQL”, and “Can we retire Legacy Customer Reporting?” The agent defaults to `OFFLINE`, with a deterministic planner and template explanation. In the Agent workspace you can inspect the plan, tool trace, and cited evidence. Use `graphmind --help` or a subcommand’s `--help` for flags and arguments.

### Inspect the included Relate directory

Directory mode keeps the graph and its snapshots available after GraphMind exits. The repository includes a prebuilt Relate 1.6.0 baseline at `storage/submission-store/`, generated from the synthetic data in `data/`. After setup, you can inspect it immediately without running ingest.

```bash
uv run --locked graphmind health --store storage/submission-store
uv run --locked graphmind impact A05 --store storage/submission-store
relate --version
relate query 'MATCH (a:Application {snapshot_id: $snapshot}) RETURN count(a) AS applications' \
  --database storage/submission-store --read-only --param snapshot=baseline-v1 \
  --mode jsonl --max-rows 1 --timeout 2s
```

The baseline has 144 nodes, 306 relationships, and 41 active integrations. Use the default Git-ignored directory, `storage/graphmind/`, for the workspace and for commands that write changes or assessments. `graphmind reset-demo --confirm` selects the baseline in that working store and retains published snapshots and assessment history.

## Configure a live model

Run `./run-llm.sh` from the project root, leave the terminal running, and open `http://127.0.0.1:8501`. The workspace starts with `LLM` selected. The launcher initializes the baseline if the store is missing or empty and reuses an existing store. It reads literal `KEY=value` provider settings from `.env`, with exported settings taking precedence. If the model is unavailable, the workspace stays open and you can select `OFFLINE`.

```bash
./run-llm.sh
GRAPHMIND_LLM_MODEL=gemini-3.1-flash-lite ./run-llm.sh
./run-llm.sh --port 8502
./run-llm.sh --demo
```

Use `--store` to select a different graph directory. The optional terminal demo uses a fresh store and exits with an error if the provider falls back to offline mode.

Set `GRAPHMIND_LLM_API_KEY` and `GRAPHMIND_LLM_MODEL` in the launching process. The optional `GRAPHMIND_LLM_BASE_URL` selects a compatible Chat Completions endpoint and defaults to `https://api.openai.com/v1`. Use an available model that supports JSON-object responses. This Bash example reads the key without echoing it. [Gemini OpenAI compatibility](https://ai.google.dev/gemini-api/docs/openai)

```bash
read -rsp 'Provider API key: ' GRAPHMIND_LLM_API_KEY
printf '\n'
export GRAPHMIND_LLM_API_KEY
export GRAPHMIND_LLM_MODEL='gemini-3.1-flash-lite'
export GRAPHMIND_LLM_BASE_URL='https://generativelanguage.googleapis.com/v1beta/openai'
uv run --locked graphmind ask --mode LLM 'Can we replace Legacy SMS Gateway with Notification Service, what breaks and what do we save?'
```

Use `--mode LLM` on the Python demo script or select `LLM` in the workspace sidebar. When launching GraphMind directly, export the provider settings first. Keep keys outside version control and screen recordings. The provider receives the question and bounded, sanitized planning and explanation inputs. GraphMind executes the read tools and computes the decisions locally. Provider errors are labeled and can trigger a deterministic fallback. Check `execution_mode` for the actual mode. The SMS assessment was verified with `gemini-3.1-flash-lite`. [Implementation status](docs/implementation-status.md)

## Data and limits

Acme Financial Services is fictional. The 13 JSON datasets in `data/` contain 203 authored synthetic metadata records. The manifest pins their checksums and counts. `tests/fixtures/` contains golden outputs and local change batches. Baseline ingest reconstructs the store from these checked-in inputs. [Dataset guide](data/README.md) · [Manifest](data/manifest.json) · [Acceptance cases](docs/04-acceptance-and-demo.md)

GraphMind supports local decision review with bounded traversals and visible coverage limits. The explorer caps the diagram at 100 nodes and 300 edges and includes a tabular view. Consolidation and retirement recommendations always require human review. Integration changes affect synthetic graph snapshots only. [Graph contract](docs/02-graph-and-data-contract.md) · [Decision contract](docs/03-agent-and-decision-contract.md)
