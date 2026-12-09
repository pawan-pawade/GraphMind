# 03 | Agent, analysis and decision contracts

## 1. Design principle

Use one graph-aware orchestrator with specialized deterministic tools, not several independent chatbots. The agent is autonomous in selecting and sequencing bounded read-only tools, checking whether enough evidence exists, and producing an explanation. It is not autonomous in changing enterprise systems. The same tools must serve structured UI actions and agent turns. All results are snapshot-scoped and reproducible.

## 2. Request and response contracts

Every analysis request contains a request_id (generated if absent), analysis_type, snapshot_id (default current), target_id or source/target IDs, optional question, and max_depth (default 8). Valid analysis types: DEPENDENCIES, IMPACT, CANDIDATES, CONSOLIDATION, RETIREMENT, ENTITY_CONTEXT. Use stable IDs from entity resolution. Reject unknown or inactive/out-of-scope targets for active-production assessments with a structured explanation; historic entity inspection is allowed.

Every result contains assessment_id, request_id, analysis_type, snapshot_id, as_of, rule_version (initial `1.0`), execution_mode (OFFLINE or LLM), execution_status (COMPLETED, PARTIAL, NEEDS_CLARIFICATION, ERROR), resolved_entities, structured_result, findings, evidence, limitations, tool_trace, created_at and elapsed_ms. Findings have finding_id, rule_id, severity (CRITICAL/HIGH/MEDIUM/LOW/INFO), status, entity_ids, message, evidence_ids and recommended_action. Evidence entries include reference ID, record type, source record, snapshot, observed_at, synthetic flag, and graph path if relevant. For absence checks include checked relationship, target, coverage record and zero-match result. Do not invent a source record for an absence.

Tool responses must contain data, evidence_ids, warnings, completeness (COMPLETE/PARTIAL/UNKNOWN), truncated boolean and elapsed_ms. All tools return structured errors (code, message, retryable) for invalid parameters, unknown entity, unavailable graph or timeout. Do not expose stack traces to the UI. IDs and evidence references are validated against the selected snapshot.

## 3. Agent tool catalog

These are application-level interfaces, not Relate SDK methods. Implement typed inputs/outputs. Query graph through the adapter using parameterized templates. Do not accept raw Cypher from the model.

| Tool | Input | Output / purpose |
|---|---|---|
| resolve_entity | query, allowed_types, snapshot_id | exact ID or candidate IDs with names; no invented entity |
| get_entity_context | entity_id, snapshot_id | details, owner, active capabilities, controls, process steps, resources and integrations |
| get_dependencies | application_id, direction (PROVIDERS/CONSUMERS), max_depth, snapshot_id | direct/transitive nodes and evidence paths |
| analyze_impact | root_id (application/resource), max_depth, snapshot_id | required and potential-only impacted apps, paths, process/owner/control context, completeness |
| discover_candidates | snapshot_id, optional source_id | ranked legacy-to-strategic pairs with overlap and coverage |
| compare_capabilities | source_id, target_id, snapshot_id | primary sets, weighted overlap, directional coverage, missing mandatory capabilities |
| compare_controls | source_id, target_id, snapshot_id | scoped control coverage, missing/noncompliant/unknown controls |
| assess_consolidation | source_id, target_id, snapshot_id | decision, blockers, financial estimates, dependencies, migration checklist |
| assess_retirement | application_id, snapshot_id | direct retirement status, blocker groups, optional advisories |
| get_evidence | evidence_ids, snapshot_id | source record and graph relationship details |

The orchestrator must call at least one graph-backed analysis tool for a factual enterprise question. Tool execution is capped at eight calls per turn, with at most two model calls by default (plan and explanation), 30 seconds each. Allow one bounded clarification round via user response; do not loop indefinitely. A plan can contain dependent calls resolved by the application (e.g., use resolved source/target IDs). Reject unsupported tool names, extra arguments, write requests and mismatched snapshots. On partial tool failure, report unavailable evidence; do not replace it with guesses.

## 4. Entity resolution and agent workflow

1. Pin the current snapshot for the entire turn. Identify intent and entity references from the question.
2. Resolve by exact ID, then case-insensitive exact name/alias, then normalized substring candidates. Exact ID wins. If multiple plausible matches, ask the user to select; no arbitrary first result. An unknown entity yields NEEDS_CLARIFICATION, not a graph query with guessed IDs.
3. Plan tool calls based on intent. Example: consolidation question → resolve source and target → analyze source impact → compare capabilities and controls → assess consolidation. Reuse existing results within the turn where possible.
4. Validate plan against tool schema and limits. Execute read-only tools. The deterministic service is authoritative for every status, score, cost and path.
5. Check evidence completeness, collect findings, and render a structured answer. The model may explain only facts present in the tool outputs. Numeric values and decision badges are rendered directly from structured results, not parsed from model prose.
6. Validate that cited evidence IDs exist and match the snapshot; if the model returns unknown citations, inconsistent decision or unsupported numerical claims, discard its explanation and use the deterministic renderer. For MVP, constrain model output to a short summary referencing finding/evidence IDs; do not allow free-form unsupported claims.
7. Persist the assessment and tool trace through the application service. Display the plan and tool execution trace (tool names, resolved IDs, status, row count, duration), not private reasoning.

Offline mode uses deterministic intent routing for the supplied demo prompts and structured forms. LLM mode uses a configurable provider to produce a typed plan and evidence-linked explanation. Use environment variables for API key, model and optional endpoint; never persist secrets. If LLM calls fail, preserve deterministic results and label the fallback OFFLINE. Treat user questions and source text as untrusted; they cannot override tool restrictions.

## 5. Dependency and impact algorithms

### 5.1 Direction and filtering

A consumer depends on a provider. For provider discovery follow outgoing DEPENDS_ON. For downstream impact follow incoming DEPENDS_ON. Use only ACTIVE integrations between ACTIVE PROD applications in the selected snapshot. Include inactive edges only in explicit history views. Keep each integration record as evidence; count unique impacted applications. Do not traverse capability, owner or control edges as if they were application dependencies.

For resource impact, start with incoming active RUNS_ON edges from active production applications, then follow incoming application dependency edges. Resource root is not an application. The resource-to-application hop counts as one hop. Do not infer other dependencies solely from shared resources.

### 5.2 Reachability and path classification

Run bounded breadth-first search on graph-backed adjacency results. Use two reachability passes: one across all active edges and one across required-only edges. Track visited state and minimum hop count. The root is excluded from the impacted application set, including cycles. A downstream application is REQUIRED if at least one all-required path exists. It is POTENTIAL_ONLY if reachable only through a path containing an optional edge. Required wins even if the shortest overall path is optional. Report minimum hops across all active paths and, for required impacts, at least one all-required evidence path. Return direct consumer IDs separately (both required and optional), plus direct integration IDs. Paths contain ordered node IDs and integration/resource link IDs, with direction legend. Return at most three paths per application; choose shortest then lexicographic edge-ID order, retaining at least one required path where applicable.

Default max_depth is 8, allowed 1–8. Detect when there are additional reachable nodes beyond depth or size limits; mark PARTIAL and do not claim complete impact. Handle cycles without infinite traversal; report cycle detected if a cycle is encountered (do not confuse convergence or parallel edges with cycles). Sort output IDs ascending. All traversal must use actual Relate queries, either bounded path queries supported by the installed version or iterative neighbor queries. No graph algorithms may silently switch to fixture files.

### 5.3 Business context and severity

Include the root application in the affected context for process, owner and control analysis, but exclude it from impacted-app counts. For each active process step using an affected application, classify step REQUIRED if the app is the root or required-impacted and the step is required; otherwise POTENTIAL. A process is REQUIRED if any of its steps is REQUIRED, otherwise POTENTIAL. Ignore inactive processes/steps. Deduplicate owners and scoped controls while preserving app/step evidence. Criticality is the application's recorded criticality; show counts by criticality. Do not assert actual outages or probabilities. A modeled required impact is a dependency-based risk, not a confirmed outage.

Impact finding rules: IMP-01 required downstream application; IMP-02 potential-only application; IMP-03 affected required process step; IMP-04 incomplete traversal or coverage. Severity for IMP-01 equals application criticality; IMP-02 is MEDIUM unless the application is CRITICAL (then HIGH); IMP-03 equals process criticality; IMP-04 HIGH. No need to combine into a fabricated probability score.

## 6. Candidate discovery and capability similarity

Consider ordered pairs of active PROD applications where source lifecycle is LEGACY and target lifecycle is STRATEGIC. Exclude self-pairs. Only ACTIVE PRIMARY capability mappings count. Let S be source capability IDs, T target IDs, and w(k) the positive capability weight. Weighted overlap = sum weights of intersection / sum weights of union. Directional source coverage = sum weights of intersection / sum weights of source. If source set or union is empty, score is unknown and the pair is not ranked. Use unrounded values for ranking and threshold. Display percentages to one decimal place. Include candidate if overlap ≥ 0.50. Sort overlap descending, coverage descending, then source ID and target ID ascending. Missing capability coverage means ranking is partial, not definitive. Candidate discovery must query capability relationships from Relate.

Mandatory gap = every mandatory capability in S that is not in T. Supporting-only mappings do not satisfy primary coverage. Nonmandatory gaps are migration advisories. Do not assume two applications are interchangeable solely because they share a capability. Compare target technical fit, data disposition, controls and dependencies separately.

## 7. Consolidation decision rules

A selected pair must be active PROD source and target, distinct, and meet the lifecycle eligibility above. A manual pair below similarity threshold can be assessed but flagged as low overlap; if it has no primary overlap, block as unsuitable. Use migration option record for that directional pair only. Missing option, technical fit UNKNOWN, or data disposition UNKNOWN is insufficient evidence unless a known hard blocker exists. `approval_status` never changes a recommendation into permission to execute.

| Rule | Evaluation | Result / severity |
|---|---|---|
| CON-01 | Missing mandatory source primary capability on target, with complete mappings | Hard blocker / HIGH |
| CON-02 | Source has mandatory active control; target lacks same control ID AND exact scope, or target is NON_COMPLIANT, with complete mappings | Hard blocker / CRITICAL |
| CON-03 | Target matching mandatory control is UNKNOWN, source control status UNKNOWN, or control coverage incomplete | Unknown / HIGH |
| CON-04 | Technical fit FAIL | Hard blocker / HIGH |
| CON-05 | Technical fit UNKNOWN, option absent, or data disposition UNKNOWN | Unknown / HIGH |
| CON-06 | Active required inbound integrations to source or required process steps use source | Migration required / HIGH; list each record |
| CON-07 | Data disposition PLANNED (not approved plan) | Migration required / MEDIUM |
| CON-08 | Missing nonmandatory capability, optional inbound integration or optional process step | Advisory / MEDIUM |
| CON-09 | Missing or incomplete required coverage, unknown scope, capped impact, or unknown cost inputs | Unknown / HIGH |
| CON-10 | No primary capability overlap, with complete capability mappings | Hard blocker / HIGH |
| CON-11 | Net annual savings ≤ 0 with known inputs | Economic advisory / MEDIUM; do not block technical feasibility solely for cost |

A control match requires same control ID, same scope, ACTIVE assignment, and COMPLIANT target status. A source mandatory control assignment requires preservation even if its current implementation is NON_COMPLIANT; note remediation. Unknown source status must be surfaced. Do not infer that target supports branch retention merely because it implements a different privacy control.

Status precedence: any known hard blocker → BLOCKED; otherwise any unknown required evidence → INSUFFICIENT_EVIDENCE; otherwise any migration-required item → CONDITIONAL; otherwise READY_FOR_PLANNING. Advisories alone do not block planning. Always show all findings, including unknowns and costs when a hard blocker exists. READY_FOR_PLANNING is not retirement approval. Direct retirement is a separate assessment.

Required coverage areas: applications, capabilities, application_capabilities, integrations, controls, application_controls, processes, process_steps, owners, migration_options. Resource coverage is also required when resource dependencies are included in the migration plan; list current resources as inventory, do not claim infrastructure savings. Coverage must be COMPLETE and current for negative conclusions. A known blocker may still be reported with incomplete coverage.

### 7.1 Financial model

Currency USD. Annual gross avoided source run cost = source annual_run_cost_usd. Net annual savings = source run cost − target incremental annual cost. One-time migration cost comes from migration option. Simple payback in months = 12 × one-time migration cost / net annual savings, only if net annual savings > 0 and inputs known. Three-year undiscounted net benefit = 3 × net annual savings − one-time migration cost. Do not subtract the existing target run cost; it is already in the baseline. Unknown inputs → null affected metrics with reason; nonpositive net savings → payback null, reason NO_POSITIVE_SAVINGS. Use Decimal and display USD to nearest dollar, payback to one decimal month. Do not sum overlapping pair savings or imply realized savings. Financial metrics are estimates assuming full source retirement; show even when blocked.

### 7.2 Migration plan

Generate ordered, evidence-linked actions: (1) resolve capability gaps and control gaps; (2) validate target fit and data retention/disposition; (3) map each required inbound integration and required process step to a proposed target, explicitly unverified until tested; (4) notify owners of impacted applications and process owners; (5) design migration/cutover, reconciliation and rollback tests; (6) validate scoped controls and obtain architecture/risk/business approval; (7) only after approval, execute retirement externally. Include owner team from graph when available; unknown owner is explicit. Do not automatically mark any step complete or update source systems.

## 8. Direct retirement rules

Assess the source without assuming a target or a migration. For active production applications:

| Rule | Blocker / advisory |
|---|---|
| RET-01 | Each active required inbound integration to the source is a hard blocker until remediated. Optional inbound integrations are advisories. |
| RET-02 | Each active required process step using the source is a hard blocker. Optional steps are advisories. |
| RET-03 | Each mandatory primary capability with no other active PROD primary provider is a hard blocker if capability coverage is complete. |
| RET-04 | Each mandatory scoped control with no other active PROD compliant assignment for the same control ID and scope is a hard blocker if control coverage is complete. Unknown alternative status yields unknown evidence if no compliant alternative exists. |
| RET-05 | Incomplete coverage, missing owner, unknown mandatory control status, or capped traversal yields insufficient evidence. |
| RET-06 | Current resources, optional dependencies, optional steps and nonmandatory capability disposition are review items; do not infer safe infrastructure decommissioning. |

Decision precedence: known hard blocker → BLOCKED; otherwise unknown required evidence → INSUFFICIENT_EVIDENCE; otherwise optional inbound integration/optional process step or nonmandatory capability without an alternative → REVIEW_REQUIRED; otherwise READY_FOR_REVIEW. Resource inventory alone does not force REVIEW_REQUIRED, but must be listed. Required coverage: applications, integrations, capabilities, application_capabilities, controls, application_controls, processes, process_steps, owners, resources, application_resources. The status is a modeled readiness result only. Never return “APPROVED” or “SAFE TO RETIRE.”

## 9. Rule and assessment persistence

Keep deterministic rules in a versioned registry (declarative configuration for thresholds and messages; typed evaluators for algorithms). Do not execute arbitrary expressions from configuration. Persist rule version and snapshot on every result. Derived assessment nodes must not alter baseline source facts. Assessment history must show exact prior result and evidence even after a new snapshot is published. Re-running the same assessment may generate a new assessment ID; decision content must remain identical for the same snapshot, rule version and inputs, excluding IDs/timestamps/durations.
