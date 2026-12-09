# 02 | Canonical graph and data contract

## 1. Source model

The baseline is a full snapshot of a fictional production application estate. `data/manifest.json` declares dataset ID, snapshot ID, as-of timestamp, currency, and 13 file entries with path, record count and SHA-256 digest. Paths are relative to the manifest directory. Do not accept absolute paths or paths escaping the dataset root. Verify the manifest before any write. Each source file has `dataset_id`, `source_system`, `source_kind`, `observed_at`, and `records`. Each record has a stable `id` unique across the baseline. The source kind is SYNTHETIC. Dates are timezone-aware ISO 8601 UTC. Monetary values are nonnegative integer USD; use Decimal for calculations. Boolean values are JSON booleans, not strings.

Attach provenance to every canonical node and edge: dataset_id, snapshot_id, source_system, source_kind, source_file (relative to data root), source_record_id, observed_at. An evidence reference is `snapshot_id:source_file:source_record_id`. For example, `baseline-v1:integrations.json:I011`. For change operations use the change file and change record ID; preserve previous record provenance in its historical snapshot. Missing evidence is represented by the scope, snapshot, rule, and the actual lookup performed, not a fabricated source record.

## 2. Canonical nodes

| Label | ID prefix | Source | Required properties (in addition to ID/provenance) |
|---|---|---|---|
| Application | A | applications | name, domain, owner_id, lifecycle, status, environment, criticality, annual_run_cost_usd, technology, deployment, data_classification, aliases |
| Owner | O | owners | name, domain |
| Capability | K | capabilities | name, weight, mandatory |
| Integration | I | integrations | consumer_id, provider_id, name, integration_type, status, required, frequency, interface_contract, data_classification, owner_id |
| Resource | R | resources | name, resource_type, environment, status |
| Control | C | controls | name, category, mandatory |
| BusinessProcess | P | processes | name, owner_id, criticality, status |
| ProcessStep | S | process_steps | process_id, sequence, name, application_id, required, status |
| MigrationOption | M | migration_options | source_application_id, target_application_id, target_incremental_annual_cost_usd, one_time_migration_cost_usd, technical_fit, data_disposition, approval_status, notes |
| Coverage | CV | coverage | area, status, scope, as_of |
| Snapshot | snapshot ID | manifest / change batch | dataset_id, as_of, currency, parent_snapshot_id (nullable) |
| Assessment | generated | agent/structured analysis | assessment_id, snapshot_id, rule_version, created_at, analysis_type, status, inputs, result, tool_trace |

Store complex properties using supported Relate scalar/list types or canonical JSON strings. Do not assume arbitrary nested maps can be stored as properties. Preserve the original normalized record for evidence inspection. `Assessment` nodes are derived, not part of baseline counts. Store result payload as a JSON string or linked immutable file with content hash if needed; the graph must retain assessment identity, snapshot and target relationships.

## 3. Canonical relationships and directions

| From | Relationship | To | Source / key |
|---|---|---|---|
| Application | OWNED_BY | Owner | applications / application ID |
| BusinessProcess | OWNED_BY | Owner | processes / process ID |
| Application | SUPPORTS | Capability | application_capabilities / AC ID; role, status |
| Application (consumer) | USES_INTEGRATION | Integration | integrations / I ID |
| Integration | CONNECTS_TO | Application (provider) | integrations / I ID |
| Integration | OWNED_BY | Owner | integrations / I ID |
| Application (consumer) | DEPENDS_ON | Application (provider) | integrations / I ID; status, required, integration_type |
| Application | RUNS_ON | Resource | application_resources / AR ID; required, status |
| Application | IMPLEMENTS | Control | application_controls / CT ID; scope, implementation_status, status |
| BusinessProcess | HAS_STEP | ProcessStep | process_steps / S ID |
| ProcessStep | USES_APPLICATION | Application | process_steps / S ID; required, status |
| MigrationOption | REPLACES_SOURCE | Application | migration_options / M ID |
| MigrationOption | PROPOSES_TARGET | Application | migration_options / M ID |
| Snapshot | HAS_COVERAGE | Coverage | coverage / CV ID |
| Assessment | ASSESSES | Application or Resource | generated assessment target(s) |
| Assessment | USES_SNAPSHOT | Snapshot | generated assessment ID |

`DEPENDS_ON` is a materialized traversal projection of the Integration record. It is not an additional business dependency. The same integration ID must appear on all four graph edges derived from that record. Two different integrations between the same applications must remain separate edges; e.g., I011 and I039. `RUNS_ON` denotes a dependency on a resource, including database, compute, storage or broker. Do not infer application-to-application dependencies just because they share infrastructure. A resource outage starts from its direct application dependents and then follows application dependencies.

Example: A01 Customer Portal → DEPENDS_ON → A04 Enterprise CRM → DEPENDS_ON → A05 Customer MDM. Failure of A05 may affect A04 and A01, not the reverse. Application dependency arrows indicate consumer to provider; they do not necessarily indicate direction of data movement.

## 4. Semantic diagram

```mermaid
erDiagram
  APPLICATION }o--o{ CAPABILITY : supports
  APPLICATION }o--|| OWNER : owned_by
  APPLICATION ||--o{ INTEGRATION : consumes
  INTEGRATION }o--|| APPLICATION : provider
  APPLICATION }o--o{ RESOURCE : runs_on
  APPLICATION }o--o{ CONTROL : implements
  BUSINESS_PROCESS ||--o{ PROCESS_STEP : has
  PROCESS_STEP }o--|| APPLICATION : uses
  MIGRATION_OPTION }o--|| APPLICATION : source
  MIGRATION_OPTION }o--|| APPLICATION : target
  SNAPSHOT ||--o{ COVERAGE : declares
  ASSESSMENT }o--|| SNAPSHOT : uses
```

The diagram is conceptual. The relationship table defines the actual property-graph projection and direction.

## 5. Source-specific schema and validation

All fields present in the supplied baseline records are required for that source shape, except explicitly nullable decision inputs below. Unknown business evidence is valid data and must not be rejected merely because it is unknown.

| File | Additional validation |
|---|---|
| applications.json | Lifecycle STRATEGIC/LEGACY; status ACTIVE/INACTIVE/RETIRED; environment PROD/NON_PROD; criticality CRITICAL/HIGH/MEDIUM/LOW; deployment CLOUD/SAAS/ON_PREM/HYBRID; classification PUBLIC/INTERNAL/CONFIDENTIAL/RESTRICTED; owner exists; annual cost may be null for unknown; aliases unique within record |
| owners.json | Nonempty name/domain |
| capabilities.json | Positive integer weight; mandatory boolean |
| application_capabilities.json | application and capability exist; role PRIMARY/SUPPORTING; status ACTIVE/INACTIVE; unique application/capability/role tuple |
| integrations.json | consumer/provider and owner exist; integration_type API/AUTH/EVENT/BATCH/CDC/SQL/DB_READ; status ACTIVE/INACTIVE; required boolean; frequency DAILY/CONTINUOUS/ON_DEMAND; consumer != provider; parallel integration IDs allowed |
| resources.json | resource_type DATABASE/MESSAGE_BROKER/OBJECT_STORAGE/COMPUTE/NETWORK_SERVICE; environment PROD/NON_PROD; status ACTIVE/INACTIVE |
| application_resources.json | application/resource exist; required boolean; status ACTIVE/INACTIVE; unique application/resource pair |
| controls.json | category PRIVACY/REGULATORY/AUDIT/FINANCE/SECURITY; mandatory boolean |
| application_controls.json | application/control exist; scope nonempty; implementation_status COMPLIANT/NON_COMPLIANT/UNKNOWN; status ACTIVE/INACTIVE; unique application/control/scope tuple |
| processes.json | owner exists; criticality enum; status ACTIVE/INACTIVE |
| process_steps.json | process/application exist; positive sequence unique per process; required boolean; status ACTIVE/INACTIVE |
| migration_options.json | source/target exist and differ; unique directional pair; technical_fit PASS/FAIL/UNKNOWN; data_disposition APPROVED_PLAN/PLANNED/UNKNOWN/NOT_REQUIRED; approval_status NOT_APPROVED/APPROVED; costs may be null for unknown |
| coverage.json | status COMPLETE/PARTIAL/UNKNOWN; scope ALL_ACTIVE_PROD_APPLICATIONS; area unique; as_of must match snapshot; 12 named areas |

Application references are exact IDs. Preserve case of IDs; normalize names only for search. Reject duplicate IDs with conflicting payloads, duplicate mapping tuples and dangling endpoints. Exact duplicate records in a single source are rejected as a manifest/data quality issue; re-ingesting the same validated snapshot is idempotent. Do not invent missing nodes. Unknown optional attributes may be rejected or explicitly stored as extensions; document the choice. Validate the complete candidate snapshot before publishing. The default ingestion mode is strict; no partial baseline graph may be presented as complete.

## 6. Graph persistence and identity

Use stable logical IDs and a snapshot namespace for physical identity (snapshot_id + logical ID). Store each snapshot's nodes and edges separately for this small MVP, or use a verified equivalent versioned representation. Every query must be scoped to the selected snapshot. Edge identity is snapshot + relationship type + source ID + target ID + source record ID. This preserves parallel integrations and makes repeated ingestion safe. Never use internal graph IDs as business IDs.

The baseline projection before any assessment contains exactly 144 nodes (20 applications, 9 owners, 18 capabilities, 42 integrations, 9 resources, 7 controls, 6 processes, 17 steps, 3 migration options, 12 coverage records, 1 snapshot) and 306 edges (20 app owners + 6 process owners + 28 supports + 168 integration-derived edges + 17 resource edges + 15 control edges + 34 step edges + 6 migration edges + 12 coverage edges). There are 41 active integrations and 39 active required integrations. The 203 source records are not the graph node count. The manifest itself is represented by the Snapshot node. If additional technical indexes or assessment nodes are present, report baseline business projection counts separately.

Use the installed Relate version to verify persistence, parameter binding, label/relationship matching, result serialization, and safe write behavior. Prefer a persistent `.rl` file or documented directory. If transaction support is insufficient for atomic snapshot publication, stage a separate validated persistent store and publish a pointer only after verification; retain old stores and ensure the pointer update is atomic. Do not use unsupported server-only procedures or assume graph constraints/index APIs exist. Use application-level uniqueness validation if required.

## 7. Coverage and missing evidence

Coverage is explicit, not inferred from a zero-row query. A negative conclusion (no required consumers, no target control, no mandatory capability mapping) is reliable only if relevant coverage is COMPLETE for the snapshot and declared scope. For this MVP, all baseline areas are complete for active production applications. Missing coverage, stale as_of, unknown status, out-of-scope target, or traversal truncation must surface as insufficient evidence unless a known hard blocker already determines the decision. Missing optional information is an advisory. Never turn missing evidence into a compliance pass.

## 8. Controlled changes

`tests/fixtures/integration_change.json` defines CH001 against baseline-v1. It deactivates I037 and inserts I043 (A20 → A11), preserving all other source records. The new snapshot is after-ch001. Apply changes to a validated copy of the source representation; allow only the declared UPDATE and INSERT operations on integrations in the MVP. Validate record identity, types, references and uniqueness. The new snapshot has 43 integration records, 41 active; its projection has 145 nodes and 310 edges. Coverage for unchanged complete source areas is carried forward under the explicit assumption that this is a complete synthetic delta; update coverage as_of to the new snapshot and record the assumption. In production this would require actual source completeness evidence.

The invalid fixture references A999. Reject it atomically. Replaying CH001 against after-ch001 must either return an idempotent already-applied response (same change ID and payload hash) or a stale-base error; never create duplicate edges. Historical baseline queries must continue returning baseline results. Reset selects the baseline snapshot; it does not erase historical assessments by default.
