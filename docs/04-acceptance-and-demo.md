# 04 | Acceptance criteria, test plan and demo

## 1. Baseline invariants

Use `data/manifest.json` and `tests/fixtures/expected_impact.json` as golden input/output contracts. The latter is a reference oracle for tests only; the application must calculate results from Relate, never read golden answers at runtime. `expected_decisions.json` contains expected candidate and retirement outcomes. Test data must be copied into temporary directories before mutation.

| Metric | Expected |
|---|---:|
| Source files | 13 |
| Source records | 203 |
| Applications (all active PROD) | 20 |
| Legacy applications | 3 |
| Capabilities | 18 |
| Integration records | 42 |
| Active integrations | 41 |
| Active required integrations | 39 |
| Graph baseline nodes | 144 |
| Graph baseline edges | 306 |
| Consolidation candidates | 3 |

Graph counts exclude derived assessment records and technical indexes. Verify source counts and digests, then compare real Relate projection counts. Portfolio annual run cost is computed from application records, not a hardcoded display value.

## 2. Golden business scenarios

### DEMO-01: Customer MDM outage (hypothetical)

Input A05, reverse impact, depth 8, baseline-v1. Direct consumers: A03, A04, A06, A13. Required impacted applications: A01, A02, A03, A04, A06, A07, A13, A14, A18, A19, A20 (11). Potential-only: none. A04 has two active integration edges to A05 (I011, I039) but is counted once. A05 is excluded from impacted count. Show path A01 → A04 → A05 with I001 and I011 or I039, and A14 → A13 → A05 with I031 and I027. In the displayed reverse traversal the same paths may be shown in reverse order with arrows labeled as impact direction. Include affected business process steps and owners. All six business processes have at least one required affected step when root context is included.

### DEMO-02: Shared database impact

Input R01 Customer PostgreSQL, depth 8. Direct applications: A04, A05. Required impacted applications: A01, A02, A03, A04, A05, A06, A07, A13, A14, A18, A19, A20 (12). Potential-only: none. The resource root is not counted as an application. The first hop is RUNS_ON, followed by reverse DEPENDS_ON. Evidence must include resource links AR001 and AR002.

### DEMO-03: Optional dependency and inactive integration

Input A11 Notification Service. Ten required impacted applications, one potential-only application (A08). A02 has a direct optional dependency I040, but an all-required path A02 → A04 → A11 exists, so classify A02 REQUIRED. A08 depends on A11 through optional I042 and has no all-required path. For A03, direct consumers are A13 and A18; I041 (A19 → A03) is inactive and must not count as direct. A19 is still impacted transitively through A13. Verify exact sets and minimum hops using golden fixture.

### DEMO-04: Candidate discovery

Expected rank: A12 → A11, A18 → A19, A03 → A04. The first two score 100.0% overlap and coverage; tie-break by source ID. The third scores 62.5% (weights 3+2 shared, 3 additional source-only). A01/A02 share digital self-service but are both strategic; they must not be suggested as legacy-to-strategic candidates. Supporting mappings do not count.

### DEMO-05: Blocked CRM consolidation

A03 Branch CRM Legacy → A04 Enterprise CRM. Mandatory gap K03 Offline branch servicing; mandatory control gap C02 with scope branch_records (CT004). Required inbound integrations I029, I033; required process step S005. Technical fit and data disposition unknown. Decision BLOCKED despite estimated net annual savings USD 170,000 and payback 21.2 months. Gross avoided run cost 240,000; incremental target cost 70,000; migration cost 300,000; three-year undiscounted net benefit 210,000. Show capability and control gaps first, then economics.

### DEMO-06: Conditional SMS consolidation

A12 Legacy SMS Gateway → A11 Notification Service. 100% overlap and coverage; mandatory control C03/customer_messaging matched (CT006 source, CT005 target). Technical fit PASS; data disposition PLANNED. Required inbound integrations I010 and I037; required process steps S007 and S012. Decision CONDITIONAL. Gross avoided cost 95,000; incremental cost 25,000; net annual savings 70,000; migration cost 60,000; payback 10.3 months; three-year benefit 150,000. Required impacted applications for A12: A03, A13, A14, A18, A19, A20 (6). Direct retirement remains BLOCKED. The plan must include integration remapping, process updates, consent verification, cutover and rollback tests, and human approval.

### DEMO-07: Ready-for-planning reporting consolidation

A18 Legacy Customer Reporting → A19 Customer Analytics BI. 100% overlap and coverage; scoped C04/customer_reporting control matched (CT007 and CT008). No required inbound integration or required process step. Optional step S014 is an advisory. Technical fit PASS; data disposition APPROVED_PLAN; retirement approval NOT_APPROVED. Decision READY_FOR_PLANNING. Net annual savings 65,000; migration cost 40,000; payback 7.4 months; three-year benefit 155,000. Direct retirement REVIEW_REQUIRED because of optional step S014. Never label it approved or safe to retire.

### DEMO-08: Maintain connected context

Apply CH001. I037 becomes inactive, I043 active A20 → A11. A12 direct required consumers decrease from A03/A20 to A03 only. Required impacted applications decrease from 6 to 5 (A03, A13, A14, A18, A19); A20 no longer impacted by A12. Required process steps S007 and S012 still use A12, because the change batch does not update process records. Consolidation remains CONDITIONAL; direct retirement remains BLOCKED. Show that one remapped integration does not resolve all retirement risks. Baseline queries remain unchanged. Reject CH_BAD referencing A999 without altering current state. Reopening the store must preserve the new snapshot.

## 3. Acceptance matrix

All rows marked P0 are required. A test double is acceptable only for unit tests; real Relate is required for integration and end-to-end graph tests.

| ID | Requirements | Test and pass condition | Priority |
|---|---|---|---|
| AC-01 | FR-01/02 | Manifest counts/hashes valid; all 203 records parsed; invalid JSON, duplicate ID, dangling endpoint, negative cost, bad enum rejected with file/record context | P0 |
| AC-02 | FR-03/04 | Real Relate baseline 144 nodes/306 edges; second ingest unchanged; reopen store and query same data | P0 |
| AC-03 | FR-05/06 | Resolve A05, MDM and Customer Master to A05; unknown name asks clarification; ambiguous substring Legacy returns selection; graph context includes owner and resources | P0 |
| AC-04 | FR-07/08 | DEMO-01 exact sets and paths; A04 counted once, both integration IDs retained | P0 |
| AC-05 | FR-08/09 | DEMO-02 exact sets; correct resource edge and process/owner evidence | P0 |
| AC-06 | FR-07/08 | DEMO-03 optional and inactive behavior; A02 required despite optional shortest path | P0 |
| AC-07 | FR-07/21 | Cycle fixture `cycle_change.json` (add A05→A01) terminates, root excluded; convergence/parallel edges not falsely flagged as cycles; depth 1 truncation reported | P0 |
| AC-08 | FR-10 | DEMO-04 exact ranking and weighted scores; supporting mappings excluded | P0 |
| AC-09 | FR-11/12 | DEMO-05 BLOCKED, exact gaps, financial metrics and evidence | P0 |
| AC-10 | FR-11/12/14 | DEMO-06 CONDITIONAL, exact dependencies, cost and checklist | P0 |
| AC-11 | FR-11/12/14 | DEMO-07 READY_FOR_PLANNING, optional advisory, no authorization | P0 |
| AC-12 | FR-13 | Retirement A03 BLOCKED (I029/I033, S005, K03, C02/branch_records); A12 BLOCKED (I010/I037, S007/S012); A18 REVIEW_REQUIRED (S014) | P0 |
| AC-13 | FR-11/12/13/21 | Remove migration option or set target fit UNKNOWN for M02 → INSUFFICIENT_EVIDENCE; set fit FAIL → BLOCKED; null cost → unknown metrics; nonpositive savings → null payback | P0 |
| AC-14 | FR-11/13/21 | Mark control coverage PARTIAL and remove a matching target control: no unsupported absence-based blocker; status insufficient unless independent hard blocker exists | P0 |
| AC-15 | FR-15/16 | Offline natural-language SMS query produces multi-tool trace and same decision as structured form; unknown/ambiguous entity asks clarification | P0 |
| AC-16 | FR-15/16/21 | Mock provider returns disallowed tool, unknown citation, or conflicting decision; plan rejected or explanation replaced, no graph writes | P0 |
| AC-17 | FR-15/16 | Configured real LLM mode executes a bounded plan and grounded response; record actual provider test. If no key, mark this gate unverified, not passed | P0 |
| AC-18 | FR-17 | Assessment persists with snapshot, rule version, evidence, trace; historic assessment unchanged after update | P0 |
| AC-19 | FR-18 | DEMO-08 valid update changes impact, baseline still queryable; invalid/stale update leaves state unchanged; reopen persists | P0 |
| AC-20 | FR-19/20 | All required UI pages usable; graph direction legend; synthetic/mode banner; explicit reset confirmation; no actual retirement control | P0 |
| AC-21 | NFR-02/03/04 | Measure ingestion/reopen/analysis on stated hardware; bounded traversal and tool caps enforced; report performance targets missed | P0 |
| AC-22 | NFR-05/08 | No secrets committed; malformed paths rejected; tool inputs parameterized; source text cannot trigger arbitrary writes | P0 |
| AC-23 | FR-22/23 | Optional export/API/search works and documented; no effect on P0 correctness | P1 |

## 4. Additional negative and boundary tests

- Unknown source/target IDs, same source and target, inactive or non-production application, target not strategic, source not legacy.
- Source with no primary capability mappings: unknown similarity; no division by zero. Zero shared capability with complete coverage: unsuitable.
- Missing owner, unknown control status, matching control ID but different scope, target control NON_COMPLIANT.
- Required path longer than optional path; cycle and parallel edge handling; depth cap and output path cap.
- Source cost zero, migration cost zero, target incremental cost greater than source cost, unknown cost. No infinity/NaN in JSON.
- Repeated ingest, corrupted checksum, stale base snapshot, duplicate change ID with different payload, missing target reference. No partial publication.
- LLM timeout, malformed plan, prompt injection requesting raw Cypher or destructive changes, invented evidence IDs. Deterministic fallback and no writes.

For mutated test datasets, recompute manifest counts/checksums only in the test's temporary copy when testing semantic behavior rather than checksum failure. Do not modify the supplied baseline.

## 5. Suggested 1–2 minute demonstration storyboard

| Time | Screen | Narrative |
|---|---|---|
| 0–15 sec | Portfolio overview and persistent Relate graph | “GraphMind connects 20 applications to capabilities, integrations, infrastructure, processes and controls.” |
| 15–35 sec | Ask impact of Customer MDM | “The agent follows actual dependencies, identifies 11 downstream applications and shows evidence paths.” |
| 35–60 sec | Consolidation ranking and CRM detail | “Similarity alone is not enough: CRM overlap is 62.5%, but offline branch servicing and retention block the migration.” |
| 60–85 sec | Ask SMS consolidation | “This pair has full overlap and estimated $70k annual savings, but two integrations and two process steps require migration.” |
| 85–105 sec | Apply CH001, compare results | “The graph updates: one downstream application is removed from the SMS blast radius, but retirement is still blocked.” |
| 105–115 sec | Assessment trace and graph store | “Each decision is traceable to source evidence and a versioned graph. Human approval is still required.” |

Show actual running Relate, not only screenshots or prompt text. Use the configured LLM mode for the agent turn if available; if offline, label it and do not claim a real model call occurred. Keep the video under two minutes. Prepare a public repository, topic `relate`, persistent store and setup instructions per current official rules.
