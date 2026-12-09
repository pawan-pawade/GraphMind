# 05 | Codex implementation plan and phase prompts

## 1. Delivery strategy

Build a vertical slice first: load baseline into real Relate, query one dependency, show one impact result, then add rationalization and the agent. The hackathon deadline is 11 December 2026 at 6 PM PST (12 December at 7:30 AM IST). Given the short time window, prioritize P0; do not add a full enterprise platform, formal ontology reasoner, Databricks workspace or separate API service. Time boxes below are planning estimates for an experienced developer using Codex, not guaranteed completion times.

## 2. Proposed implementation repository layout

The supplied package contains documentation and data only. Codex creates the implementation files after reading the contracts.

| Path | Responsibility |
|---|---|
| AGENTS.md, docs/, data/ | Existing specification and immutable source fixtures |
| pyproject.toml, dependency lock, .env.example | Packaging, verified dependencies, configuration |
| src/graphmind/models/ | Typed source, canonical, request/result, evidence and assessment contracts |
| src/graphmind/ingestion/ | Manifest reader, validation, normalization, change batch handling |
| src/graphmind/graph/ | Graph adapter, real Relate implementation, query templates, snapshot repository |
| src/graphmind/services/ | Entity search, context, impact, capability, control, consolidation, retirement, evidence, assessment |
| src/graphmind/agent/ | Tool registry, planner, provider adapter, orchestration, grounded renderer |
| src/graphmind/ui/ | Streamlit application and page components |
| src/graphmind/cli.py | Ingest, validate, query, assess, update, reset, health commands |
| config/ | Rule version, thresholds, limits and graph path |
| tests/unit/, tests/integration/, tests/e2e/ | Automated tests; supplied golden fixtures remain in tests/fixtures/ |
| storage/ | Persistent Relate store(s), snapshot pointer and assessment payloads if needed |
| docs/implementation-status.md | Phase gates, actual tests, known limitations |

Keep imports modular and dependency direction from UI/agent to services to graph adapter. Use a single graph-owning process. CLI operations must not write while UI owns the same store. Avoid unverified SDK methods. Use the Relate skill and official docs to determine supported syntax. Pin the tested package version and record OS/Python compatibility.

## 3. Master prompt to paste into Codex

> Act as the lead software architect and senior Python engineer for GraphMind. Read AGENTS.md, all five numbered docs, data/README.md, the manifest, source files and golden fixtures. Build the application incrementally using the exact functional, graph, decision and acceptance contracts. This repository is a specification-and-data package; no implementation is supplied. Do not invent Relate APIs, replace the supplied dataset, hardcode expected answers, or silently substitute a mock graph. Start with Phase 0 only. Inspect the environment and official Relate documentation, verify the installed SDK and persistent graph behavior, then report actual results and blockers. Wait for the next phase instruction. At every gate, run relevant tests, report failures honestly, and preserve all source fixtures. Do not publish or submit anything without approval.

## 4. Phase 0 — Environment and Relate proof (1–2 hours)

**Prompt:** Read all project contracts. Inspect Python, OS, dependency availability and workspace. Initialize packaging and test setup. Install the verified Relate Python distribution and optional Codex skill using official documentation. Prove a persistent graph can be created, written, queried, closed and reopened. Verify parameter binding, edge properties, parallel edges, supported transactions/staging, result format and query limits. Record exact package version and tested commands. Implement only the minimal graph adapter proof and tests, not the full application. If SDK unavailable, report blocker and propose a documented Relate CLI integration alternative; do not use a mock as the delivered backend.

Gate: actual Relate persistence and query proof passes. Document environment and verified API usage. No claim of success if the SDK was not executed.

## 5. Phase 1 — Metadata and graph ingestion (3–4 hours)

**Prompt:** Implement FR-01 through FR-04 and the source/graph contract. Create Pydantic source models, manifest validation, checksums, reference validation, provenance, stable IDs and canonical graph projection. Load all 13 source files into real Relate. Implement strict validation, idempotent baseline ingestion, snapshot selection and health. Create CLI validation/ingestion commands and unit/integration tests. Verify 203 source records, 144 graph nodes, 306 edges, 42 integrations and 41 active. Reopen and query the persistent store. Do not implement agent or UI yet. Do not read expected results at runtime.

Gate: AC-01 and AC-02 pass, with actual graph counts and persistent path documented.

## 6. Phase 2 — Dependency and impact services (3–4 hours)

**Prompt:** Implement FR-05 through FR-09 and decision contract section 5. Use graph-backed entity resolution, forward/reverse traversal, required/potential classification, cycle protection, bounded paths, infrastructure impact and business context. Add CLI commands and tests for A05, R01, A11, A03, A12 and A17. Validate exact golden impact sets and evidence paths. Ensure A04 parallel integrations are retained, A02 required path wins, A08 optional-only and I041 inactive. Test cycles, depth truncation and missing coverage. Do not implement consolidation or LLM yet.

Gate: AC-03 through AC-07 pass against real Relate.

## 7. Phase 3 — Consolidation and retirement (3–4 hours)

**Prompt:** Implement FR-10 through FR-14 using decision contract sections 6–9. Create versioned deterministic rule registry, candidate discovery, weighted Jaccard, directional coverage, scoped control comparison, feasibility, costs, direct retirement assessment and migration plan. Verify the three candidate pairs and exact golden decisions. Add negative tests for unknown coverage, unknown or failed fit, missing option, control scope mismatch and nonpositive savings. Never use LLM for scores or decisions. Include evidence IDs and rule IDs on every finding.

Gate: AC-08 through AC-14 pass. Show the three assessments and retirement statuses from actual graph data.

## 8. Phase 4 — Agent orchestration and assessment history (3–4 hours)

**Prompt:** Implement FR-15 through FR-17. Create typed tool registry and bounded orchestrator. Implement offline planner and deterministic renderer first, then configurable real LLM provider with typed plan/explanation. Restrict tools to read-only graph-backed services; persist assessment via application service. Validate model citations and decisions; fallback on invalid output, timeout or missing key. Add tests for multi-tool SMS query, clarification, disallowed tool, prompt injection, invented citations and conflicting decisions. Run real provider test if a user-supplied key is available; otherwise record the unverified gate. Do not expose secrets or hidden reasoning.

Gate: AC-15, AC-16, AC-18 pass; AC-17 passes only after actual provider execution.

## 9. Phase 5 — Controlled updates and Streamlit UI (4–5 hours)

**Prompt:** Implement FR-18 through FR-21 and all required UI pages. Apply CH001 as a new snapshot with atomic publication, retain baseline and historical evidence. Reject CH_BAD and stale changes without state mutation. Provide explicit reset. Build Streamlit overview, graph explorer, impact, consolidation, retirement, agent workspace and history. Use actual services, not hardcoded screen values. Show backend, snapshot, synthetic data, execution mode and evidence. Keep UI graph bounded and provide tabular fallback. Test exact before/after impact and persistence. Run end-to-end acceptance tests and record actual performance.

Gate: AC-19 through AC-22 pass; all previous gates remain green. If time is limited, prioritize functional tables and evidence over visual polish.

## 10. Phase 6 — Packaging and demo (1–2 hours)

**Prompt:** Review all P0 requirements and acceptance cases. Run clean-install smoke test, unit/integration/end-to-end tests, and actual Relate demo. Document tested commands, version, store path, setup, sample prompts, data provenance, LLM configuration and limitations. Ensure persistent graph can be inspected after restart. Prepare a concise demo script using the storyboard. Create submission checklist, but do not publish or submit without explicit user approval. Do not claim unexecuted tests passed.

Gate: all P0 acceptance tests passed or explicitly listed as blockers. A working Relate integration and persistent graph are mandatory for hackathon eligibility; the specification alone is not a submission.

## 11. Proposed command contract

Codex should implement and document equivalent CLI commands; these are desired interfaces, not existing executable commands in this package.

| Command intent | Arguments / expected output |
|---|---|
| validate | manifest path; source counts and errors |
| ingest | manifest path, store path; snapshot ID and graph counts |
| health | store path; backend, version, current snapshot |
| impact | root ID, snapshot, depth; structured impact result |
| candidates | snapshot; ranked candidate list |
| consolidate | source ID, target ID, snapshot; decision and costs |
| retire-assessment | application ID, snapshot; blockers and advisory items |
| ask | natural-language question, mode; assessment and trace |
| apply-change | change fixture path; new snapshot or validation error |
| reset-demo | explicit confirmation; select baseline |
| ui | launch Streamlit with configured persistent graph |

Use a single process for writes. CLI may use a separate process only when UI is stopped or via an explicitly designed single-owner service. No automatic graph reset on startup.

## 12. Hackathon checklist

- Public GitHub repository tagged `relate`; optional additional tag `relate-neo4j-hackathon`.
- README explaining the problem, connected context, actual Relate use, setup and first result.
- Persistent Relate store or clearly documented inspectable persistent store as required by current rules.
- Working application with Relate actually running; include implementation or prompts used as appropriate.
- 1–2 minute demo video showing graph-aware agent, evidence and update.
- No secrets, real customer data or unlicensed assets; document synthetic dataset and dependencies.
- Verify official rules at https://relate.devpost.com/rules and submission checklist at https://relate.devpost.com/ before submission. User handles publication and submission.
