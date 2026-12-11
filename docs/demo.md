# Record the GraphMind demo

Start with a fresh store and the repository root as the working directory. Follow the README setup and rehearse the SMS question in `LLM` mode before recording. Keep provider credentials out of the recording. [Setup and model configuration](../README.md)

```bash
mkdir -p storage
demo_dir=$(mktemp -d storage/recording.XXXXXX)
uv run --locked graphmind ingest --store "$demo_dir"
uv run --locked graphmind ui --store "$demo_dir"
```

Open the workspace at `http://127.0.0.1:8501`. Use the sidebar to switch modes and use the execution mode printed with each answer in the narration.

| Time | Action | What to say |
| --- | --- | --- |
| 0–15s | Open Portfolio, then Graph explorer. Show the backend and snapshot badge. | “GraphMind uses an embedded Relate graph to connect 20 synthetic applications to integrations, capabilities, infrastructure, processes, and controls.” |
| 15–35s | In Agent, run “Impact of Customer MDM” in `OFFLINE` mode. Open **Plan and tool trace** and show a path in **Structured result**. | “A Customer MDM outage has 11 required downstream applications. The graph keeps both integrations into Enterprise CRM and counts the application once.” |
| 35–60s | In Consolidation, show the ranked pairs and assess A03 → A04. | “Branch CRM has 62.5% overlap with Enterprise CRM. The offline branch-servicing capability and retention control still block consolidation.” |
| 60–85s | Switch to `LLM` mode in Agent and ask “Can we replace Legacy SMS Gateway with Notification Service, what breaks and what do we save?” | “The SMS pair has full overlap and $70,000 in estimated annual net savings. Two integrations and two required process steps make the decision conditional.” |
| 85–105s | In Data & history, confirm and apply CH001. Expand **Compare impact around the latest change**, select A12, and click **Compare snapshots**. | “This remap lowers required SMS impact from six applications to five. A20 drops out, but the remaining dependencies still block retirement.” |
| 105–115s | Open the SMS assessment under **Saved assessments**. Cut to the reopened graph in the terminal. | “The original assessment still uses the baseline evidence. The local graph retains both snapshots. Any migration or retirement requires human approval.” |

Prepare the closing terminal shot by stopping the workspace and opening the same store from a fresh process.

```bash
uv run --locked graphmind health --store "$demo_dir"
uv run --locked graphmind health --store "$demo_dir" --snapshot baseline-v1
```

For a CLI rehearsal outside the recording, run `uv run --locked python scripts/demo.py` with `--mode LLM` if configured. The rehearsal creates its own store and checks the persisted baseline assessment after CH001. [Acceptance storyboard](04-acceptance-and-demo.md#5-suggested-12-minute-demonstration-storyboard)
