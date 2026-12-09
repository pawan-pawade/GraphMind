# 01 | Product and software requirements

**GraphMind — An Agentic AI System for Enterprise Application Dependency, Impact Analysis, and Consolidation**

Version 1.0 · Hackathon MVP · 9 December 2026

## 1. Business context and objective

Enterprises maintain hundreds or thousands of applications across business domains. Applications depend on other applications through APIs, events, batch feeds, databases, authentication and shared infrastructure. CMDBs, enterprise architecture repositories, integration catalogs, control registers and process maps each expose only part of this picture. An architecture team cannot reliably estimate a change's blast radius or retire a redundant application without connecting these records.

GraphMind builds a connected application knowledge graph from those sources and provides a graph-aware agent that discovers dependencies, identifies impacted business processes, compares capability coverage, assesses consolidation economics and exposes retirement blockers. It must demonstrate that connected evidence changes the recommendation: applications with overlapping capabilities can still be unsafe to consolidate.

### 1.1 Intended users

| Persona | Need | Decision supported |
|---|---|---|
| Enterprise architect | Understand application landscape and overlapping capabilities | Target architecture and rationalization |
| Application owner | Understand dependencies and planned change impact | Change readiness and stakeholder notification |
| Portfolio manager | Compare recurring cost and migration investment | Prioritize consolidation candidates |
| Risk/compliance reviewer | Verify controls and retention obligations | Review or block retirement |
| Operations engineer | Trace infrastructure or integration failure | Identify potentially affected applications and teams |

### 1.2 Outcomes and success metrics

- Reproduce the 203-record synthetic baseline and all expected graph counts.
- Identify direct and transitive application impact, with paths and evidence, without double-counting applications.
- Distinguish capability similarity from consolidation feasibility and from retirement authorization.
- Produce an ordered migration recommendation with explicit blockers, unresolved evidence and financial assumptions.
- Demonstrate a graph update that changes the impact analysis without rebuilding the application.
- Demonstrate one agent turn with a visible plan, multiple tool calls, and evidence-linked response. Offline mode remains reproducible.

The project is decision support, not a change-management execution platform. A recommendation is never a retirement approval or a guarantee of actual downtime or cost savings.

## 2. Scope and priorities

P0 is required for the demo. P1 is optional only after all P0 gates pass. P2 is future work.

| Priority | Scope |
|---|---|
| P0 | Local JSON ingestion, schema/reference validation, graph persistence, graph explorer, dependency and infrastructure impact, candidate discovery, pair assessment, retirement assessment, deterministic costs, evidence, bounded agent orchestration, offline mode, configured LLM mode, controlled snapshot update, tests |
| P1 | CSV source adapter, export assessment to JSON/CSV, saved assessment filters, capability heatmap, read-only API, full-text or vector-assisted entity discovery if supported by installed Relate |
| P2 | Live ServiceNow/CMDB, LeanIX or other EA tools, cloud discovery, Databricks integration, event-driven ingestion, enterprise SSO, real-time telemetry, automated approvals, production multi-tenancy |

No real enterprise metadata, personal data, cloud credentials, external crawling, automatic decommissioning or actual access-control changes are in scope. No full OWL reasoner is required: the MVP uses a typed semantic graph and deterministic constraints; formal RDF/OWL/SHACL projection is a P2 extension.

## 3. Logical architecture

The following is the required logical flow; the implementation may use a single Python process.

```mermaid
flowchart TD
  S[CMDB / EA / integration / process / control fixtures] --> V[Manifest and source validation]
  V --> N[Canonical normalization and semantic checks]
  N --> G[(Persistent Relate knowledge graph)]
  U[Controlled change batch] --> V
  G --> Q[Graph query and evidence services]
  Q --> D[Dependency and impact analysis]
  Q --> C[Capability overlap and consolidation]
  Q --> R[Retirement risk and migration planning]
  D --> A[Bounded agent orchestrator]
  C --> A
  R --> A
  L[LLM adapter or offline planner] <--> A
  A --> G
  A --> UI[Streamlit workspace and graph explorer]
```

The orchestrator writes assessment metadata through a controlled application service only. The LLM cannot write the graph. Source facts are separated from derived assessments. The graph must be queried for actual analysis; do not simply load the original JSON into an LLM prompt or implement all reasoning against fixture dictionaries.

### 3.1 Components and responsibilities

| Component | Responsibility |
|---|---|
| Source adapter | Read manifest, validate source files, attach record-level provenance |
| Canonical validator | Enforce IDs, data types, relationship endpoints, enum values and cross-record constraints |
| Graph adapter | Verified Relate connection, transaction/staging, upsert, snapshot-aware read and health check |
| Graph query service | Parameterized templates, neighbors, reverse/forward traversal, process/control/capability/resource context |
| Impact service | Compute unique direct/transitive dependencies, hard/optional impact and paths |
| Rationalization service | Find overlapping primary capabilities; compare target coverage, controls, feasibility and costs |
| Retirement service | Determine current blockers and ordered migration actions |
| Agent orchestrator | Resolve entities, plan bounded calls, execute tools, validate evidence, compose result |
| Assessment repository | Store immutable assessment result, trace, snapshot, evidence references |
| Streamlit UI | Portfolio overview, graph exploration, analysis forms, agent chat, update and history |

### 3.2 Technology decisions

Python 3.11+; Pydantic v2 for contracts; Relate embedded Python package for the graph; Streamlit for UI; pytest for tests; standard library for JSON, hashes, UTC timestamps, logging and financial arithmetic; a small provider adapter for LLM calls. Prefer a local virtual environment. Docker is optional. Use one owning process and one persistent graph path. If a separate API is added, it must own the graph; the UI must not independently open a second writer. Do not introduce Kafka, Spark, a second graph database, or an orchestration framework unless justified and approved.

## 4. Use cases

### UC-01 — Application dependency discovery
Actor: enterprise architect. Select an application by stable ID or exact/unique alias. Show upstream providers (outgoing dependencies) and downstream consumers (incoming dependencies), direct and transitive, integration type, required flag, status, and source evidence. Show a bounded graph view. If a name is ambiguous, ask for selection rather than guessing. Inactive integrations remain visible in history but do not participate in current impact.

### UC-02 — Change impact and blast radius
Actor: application owner. Select an application or infrastructure resource and an as-of snapshot. Traverse active dependency edges in reverse. Separate required impact from potential-only impact; include direct consumers, minimum hops, paths, owners, business processes, mandatory controls and criticality. An outage assumption is a hypothetical scenario, not an observed incident. Display uncertainty if coverage is incomplete or traversal is capped.

### UC-03 — Redundant application discovery
Actor: portfolio manager. Find active legacy source applications and active strategic target applications sharing primary business capabilities. Compute weighted Jaccard overlap and directional coverage. Exclude supporting-only mappings from the score. Show capability gaps, technical fit and evidence. Rank by overlap, then coverage, then stable IDs. Do not label similarity alone as safe consolidation.

### UC-04 — Consolidation assessment
Actor: enterprise architect. Assess a source → target pair. Compare mandatory capabilities, scoped controls, migration feasibility, dependencies, process steps, data disposition and financial assumptions. Return BLOCKED, CONDITIONAL, READY_FOR_PLANNING or INSUFFICIENT_EVIDENCE. Show net annual savings, one-time cost, simple payback and blockers independently. A blocked candidate may still have positive estimated savings; do not hide the blocker.

### UC-05 — Application retirement risk
Actor: risk reviewer. Assess retirement without assuming migration. Identify required inbound integrations, required process steps, uniquely supported mandatory capabilities, sole scoped controls, incomplete evidence and optional dependencies. Return BLOCKED, REVIEW_REQUIRED, READY_FOR_REVIEW or INSUFFICIENT_EVIDENCE. Produce a migration checklist and never authorize decommissioning.

### UC-06 — Graph-aware natural language agent
Actor: architect. Ask “Can we replace Legacy SMS Gateway with Notification Service, what breaks and what do we save?” Resolve source and target, call dependency, capability/control and consolidation tools, return a grounded response and trace. The same deterministic services must power both structured forms and the agent. The agent may ask for clarification and may not invent IDs, facts, costs or paths.

### UC-07 — Maintain connected context
Actor: demo administrator. Apply an explicit local change batch to deactivate one integration and insert a replacement. Validate base snapshot and all references; publish a new snapshot only if valid. Re-run impact and compare results. Reject invalid or stale changes without altering the current graph. Keep historical assessment evidence resolvable.

## 5. Functional requirements

| ID | Priority | Requirement |
|---|---|---|
| FR-01 | P0 | Load the baseline manifest and all 13 JSON source files; verify counts and SHA-256 hashes before normalization. |
| FR-02 | P0 | Validate schemas, IDs, references, enums, amounts, dates and graph edge endpoints; report file and record errors. |
| FR-03 | P0 | Project canonical entities and typed relationships into real Relate; repeated ingestion is idempotent. |
| FR-04 | P0 | Persist graph and current snapshot; reopen without re-ingestion; expose health and backend identity. |
| FR-05 | P0 | Search applications by ID, name and alias; ambiguous matches require selection. |
| FR-06 | P0 | Retrieve application details, owners, capabilities, controls, processes, integrations and resources. |
| FR-07 | P0 | Traverse forward and reverse dependency graphs with active filtering, hop cap and cycle protection. |
| FR-08 | P0 | Compute application and infrastructure impact, required/potential-only status, direct consumers, minimum hops and evidence paths. |
| FR-09 | P0 | Compute impacted process steps, processes, owners and controls from impacted applications. |
| FR-10 | P0 | Discover and rank legacy-to-strategic candidates using primary capability overlap. |
| FR-11 | P0 | Assess selected pair using mandatory capability/control gaps, fit, disposition, dependency and process evidence. |
| FR-12 | P0 | Calculate annual savings and simple payback with USD assumptions; unknown or nonpositive savings must be explicit. |
| FR-13 | P0 | Assess retirement without assuming migration; report blockers and optional advisory items. |
| FR-14 | P0 | Generate ordered migration checklist, responsible team and evidence; require human approval. |
| FR-15 | P0 | Route natural-language questions to bounded typed tools; support clarification and multi-tool execution. |
| FR-16 | P0 | Provide offline deterministic planning/rendering and configured LLM planning/explanation; label execution mode. |
| FR-17 | P0 | Persist assessment ID, snapshot, rule version, inputs, outputs, evidence and tool trace. |
| FR-18 | P0 | Validate and apply controlled change batch atomically; reject invalid/stale batches; preserve historical snapshot context. |
| FR-19 | P0 | Show dashboard, graph explorer, impact, consolidation, retirement, agent workspace and assessment history. |
| FR-20 | P0 | Provide baseline reset for local demo with explicit confirmation; no production actions. |
| FR-21 | P0 | Return structured errors, missing evidence, truncation and data coverage status. |
| FR-22 | P1 | Export assessment as JSON/CSV and provide optional read-only API. |
| FR-23 | P1 | Use Relate-supported full-text/vector search for candidate entity retrieval if available; deterministic IDs remain authoritative. |

## 6. UI requirements

### Portfolio overview
Show active applications, legacy applications, annual portfolio run cost (sum of active applications only), active integrations, capability count, current snapshot and graph backend. Display the three candidate pairs and their status after assessment. Show synthetic-data banner and LLM mode. No fabricated KPIs.

### Graph explorer
Search and select entity. Display a bounded node/edge graph, relationship direction legend, details panel, active/inactive filter, upstream/downstream selector and evidence table. Use a graph library compatible with Streamlit or a simple interactive network component; provide a tabular fallback. Edge arrows represent consumer → provider, not flow of data. Distinguish integrations, resources, capabilities, controls and process steps by label or color. Highlight the selected evidence path. Limit displayed nodes to 100 and state truncation.

### Impact workspace
Select application/resource, depth (1–8), and scenario type. Show required and potential-only counts, direct vs transitive, criticality, impacted processes, owners, controls and expandable paths. Include source record IDs. Distinguish root application from downstream impacts.

### Consolidation workspace
Candidate ranking table: source, target, weighted overlap, source coverage, status, estimated net annual savings and payback. Pair detail: capability comparison, control gaps, required integration/process migrations, technical fit, data disposition, cost assumptions and ordered action plan. Show hard blockers before financial benefits.

### Retirement workspace
Select application; display status, blocker groups, optional advisories, missing evidence, proposed migration checklist and approval disclaimer. No “retire now” button.

### Agent workspace
Chat input, example prompts, resolved entities, plan and tool trace, structured answer, evidence links and follow-up clarification. Display concise tool call names, parameters, result counts and elapsed time, not hidden chain-of-thought. Allow users to open cited graph entities and records.

### Data and assessment history
Show manifest, counts, validation issues, current snapshot, last change, assessment history and mode. Allow apply supplied valid/invalid fixture and reset only with explicit confirmation. Historic assessments must display their original snapshot, not current facts as if they were historical.

## 7. Non-functional requirements

| ID | Requirement / acceptance target |
|---|---|
| NFR-01 | Local setup from clean checkout with documented prerequisites; no cloud account for offline demo. |
| NFR-02 | Baseline ingestion and graph reopen complete within 30 seconds on a typical developer laptop, excluding dependency installation. Record measured hardware and results; target, not guarantee. |
| NFR-03 | Typical deterministic analysis completes within 3 seconds for supplied fixture; LLM timeout 30 seconds per call, at most two model calls per turn by default. |
| NFR-04 | Maximum depth 8, maximum 1000 visited applications and 2000 traversed edges per analysis; cap output paths at 3 per impacted application. Return partial/unknown if caps affect completeness. |
| NFR-05 | Typed contracts, modular services, parameterized queries, no secrets in logs, safe JSON parsing and allowlisted tool calls. |
| NFR-06 | All decisions reproducible for same snapshot, inputs and rule version; stable ordering and decimal arithmetic for currency. |
| NFR-07 | Snapshot update all-or-nothing; previous snapshot remains accessible; single writer. |
| NFR-08 | Agent explanations cite evidence IDs, never assert unsupported facts; fallback if LLM unavailable or output invalid. |
| NFR-09 | Explicit synthetic provenance and incomplete-evidence handling; no real customer data. |
| NFR-10 | Unit tests plus real Relate integration tests and end-to-end acceptance tests. Record actual results, do not skip required tests silently. |

## 8. Assumptions and design choices

Acme Financial Services, costs, control status, dependencies and migration feasibility are fictional. The baseline is a complete synthetic inventory within its declared scope, not a real-world assertion of completeness. Required dependencies represent modeled operational necessity, not measured outage probabilities. Cost estimates assume full source retirement and incremental target cost only; no discounting, tax, contractual penalties or overlapping migrations. A single source-to-target pair is assessed at a time; multi-application consolidation is future work. The MVP is standalone and local; the supplied requirements do not mandate an enterprise ontology platform or Databricks infrastructure.
