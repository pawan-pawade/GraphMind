# GraphMind | Codex implementation brief

**Enterprise Application Intelligence Agent** · Specification release 1.0 · 9 December 2026

This is a requirements-and-data package, not a working application. It contains no application source code. Use it as the starting repository for Codex to build a working Relate-based hackathon MVP.

## Start here

1. Extract this package into an empty project directory (or a new branch in your existing repository).
2. Open that directory in Codex. Keep `AGENTS.md` at the repository root.
3. Ask Codex to read `AGENTS.md`, `docs/01-requirements.md` through `docs/05-implementation-plan.md`, and `data/README.md` before making changes.
4. Use the phase prompts in `docs/05-implementation-plan.md`. Start with Phase 0, then continue through the MVP gates. Do not ask Codex to replace the supplied fixtures with random data.
5. Review actual test results, inspect the persistent Relate graph, and run the demo script before submission.

## Contents

| File | Purpose |
|---|---|
| AGENTS.md | Persistent instructions for Codex, architectural constraints, definition of done |
| docs/01-requirements.md | Product scope, use cases, functional and non-functional requirements, architecture and UI |
| docs/02-graph-and-data-contract.md | Canonical graph schema, source schemas, validation, provenance, snapshots |
| docs/03-agent-and-decision-contract.md | Agent planning, tool interfaces, impact, consolidation and retirement algorithms |
| docs/04-acceptance-and-demo.md | Acceptance matrix, test cases, expected business outputs, demo storyboard |
| docs/05-implementation-plan.md | Phased Codex prompts, proposed implementation layout, hackathon checklist |
| docs/dataset-validation.md | Dataset QA checks and limits |
| data/README.md | Dataset guide and record counts |
| data/manifest.json | Baseline snapshot, source files, checksums and counts |
| data/*.json | 13 coherent synthetic source datasets, 203 records |
| tests/fixtures/*.json | Golden impact and consolidation outputs, valid and invalid change batches |

## Recommended implementation

Python 3.11+, Relate by Neo4j embedded Python library, Pydantic v2, Streamlit, pytest and a provider-independent LLM adapter. The default is a single local process with a persistent graph; no live Databricks, CMDB, Neo4j server, or external cloud platform is needed. A deterministic offline planner and explanation renderer are required; a real LLM integration is also required for the full agentic demo, configured with a user-supplied key. An in-memory test double is not an acceptable substitute for the Relate integration.

## Synthetic enterprise

Acme Financial Services is fictional. The fixtures contain application metadata, not customer data. Three designed consolidation candidates are Branch CRM Legacy → Enterprise CRM, Legacy SMS Gateway → Notification Service, and Legacy Customer Reporting → Customer Analytics BI. The first is blocked, the second needs a migration plan, and the third is ready for planning (not approved for retirement).

## External references

- Relate documentation and installation: https://relatedb.ai/docs/get-started/install
- Relate repository: https://github.com/relatedb/relate
- Neo4j developer overview: https://neo4j.com/developer/relatedb/
- Neo4j GraphAcademy Python tutorial: https://graphacademy.neo4j.com/courses/relate-get-started-python
- Hackathon overview and submission requirements: https://relate.devpost.com/
- Official rules: https://relate.devpost.com/rules

References checked 9 December 2026. Verify the installed SDK and current official rules during implementation. This package does not contain an installed SDK, a generated Relate store, credentials, or a completed hackathon submission.
