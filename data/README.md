# Sample dataset — Acme Financial Services

All records are fictional, synthetic enterprise metadata. They contain no customer-level data, credentials, real organizations, or measured costs. Source system names represent types of enterprise repositories, not live connections. The baseline snapshot is `baseline-v1` as of 2026-12-01 UTC; amounts are USD.

## Source inventory

| File | Records | Meaning |
|---|---:|---|
| applications.json | 20 | Application inventory, lifecycle, cost, criticality, owner, technology |
| owners.json | 9 | Accountable teams |
| capabilities.json | 18 | Business capabilities, weight, mandatory flag |
| application_capabilities.json | 28 | Primary/supporting capability assignments |
| integrations.json | 42 | Consumer/provider dependencies, type, status, required flag |
| resources.json | 9 | Databases, broker, storage, compute and network services |
| application_resources.json | 17 | Application-to-resource dependencies |
| controls.json | 7 | Mandatory privacy, audit, finance, regulatory and security controls |
| application_controls.json | 15 | Scoped control implementation evidence |
| processes.json | 6 | Business processes, owner and criticality |
| process_steps.json | 17 | Ordered application-dependent process steps |
| migration_options.json | 3 | Directional migration cost and feasibility assumptions |
| coverage.json | 12 | Explicit baseline source completeness by area |
| **Total** | **203** | **13 source files** |

`manifest.json` lists all files with counts and SHA-256 checksums. Every file is a JSON envelope containing source system, synthetic provenance, observed timestamp and records. Stable record IDs are used for joins and evidence. The graph projection is specified in `docs/02-graph-and-data-contract.md`; source records and graph nodes are not one-to-one.

## Designed scenarios

- A05 Customer MDM has four direct consumers and 11 unique required downstream applications. A04 has two integrations to A05, testing deduplication.
- R01 Customer PostgreSQL is shared by A04 and A05; resource impact is distinct from application dependency inference.
- A11 Notification Service has an optional-only downstream application A08; A02 is still required through a separate hard path. I041 is inactive and must not count as a current dependency.
- A03 Branch CRM Legacy has a mandatory offline branch capability and a scoped retention control not covered by A04 Enterprise CRM. Positive savings do not remove these blockers.
- A12 Legacy SMS Gateway has a viable target A11 but two required integrations and two process steps need migration.
- A18 Legacy Customer Reporting has a viable target A19 and an optional process step to review. It is ready for planning, not approved for retirement.
- CH001 remaps A20's SMS integration from A12 to A11. It does not change process steps. CH_BAD references an unknown application and must be rejected.

## How to use

Read the manifest first. Validate every record and reference. Load the supplied data into Relate and query the graph to derive decisions. Do not replace the dataset with randomly generated records or read golden answers in application logic. Keep these baseline files immutable. For tests that mutate data, use temporary copies and regenerate manifest checksums only for those copies.

Golden results and change batches are in `../tests/fixtures/`. The golden files are expected outcomes, not source data to ingest. See the acceptance document for test details.
