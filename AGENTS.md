# Codex repository instructions — GraphMind

## Mission
Build the local Enterprise Application Intelligence Agent described in `docs/01-requirements.md`. Use the supplied synthetic metadata as the baseline and Relate as the actual connected context store. Deliver an executable, testable demo, not a collection of mock screens.

## Before editing
- Read all five numbered documents, `data/README.md`, `data/manifest.json`, and the golden fixtures. Inspect the workspace; preserve existing user work.
- Use the numbered requirements and acceptance IDs as the implementation checklist. If requirements conflict, the decision and graph contracts govern semantics, the acceptance fixtures govern expected baseline results, and the product requirements govern scope. Flag contradictions rather than silently changing data or expectations.
- Start with the phase requested by the user; if none, start with Phase 0. Do not implement later phases prematurely. Report blockers and stop at a failed gate.
- Consult the official Relate docs and installed version. The Python distribution is documented as `relate-db`; verify the import, connection, transaction, parameter binding, result and persistence APIs in the actual environment. Use the official Relate skill for Codex if available. Never fabricate an SDK method or assume Neo4j server-specific procedures work.

## Mandatory architecture decisions
- Relate is the default and authoritative graph for application queries, impact traversal, capability comparison, and evidence retrieval. Use a graph adapter; a test double may be used for unit tests only. Do not silently fall back to a mock when Relate fails.
- Use a persistent local store, a single writer, and a single owning application process. Store facts and assessment records with snapshot IDs. Use verified transactions or staged atomic publication. No concurrent independent writers.
- Model `consumer DEPENDS_ON provider`. Impact follows the reverse direction. Keep individual integration IDs and inactive records; deduplicate impacted applications, not integrations. Follow the exact graph contract.
- All business decisions, graph traversals, rule results, scores, costs, and blockers are deterministic. The LLM may plan bounded read-only tool calls and explain returned evidence; it cannot invent facts, override results, run arbitrary Cypher, or approve changes.
- No production changes, actual application retirement, real credentials in source control, or external metadata collection. Ingest local files and explicit demo changes only. Never send secrets or raw documents to the model.
- Keep input fixtures immutable. Tests may copy and modify fixtures in temporary directories. Do not weaken tests or edit expected outputs to make a faulty implementation pass.
- Use typed request/result contracts, explicit error handling, parameterized graph queries, stable IDs, UTC timestamps, bounded traversals, and deterministic sorting. Avoid unnecessary services and frameworks.
- If no LLM key is available, the offline demo must still work and be clearly labeled. Do not present offline template explanations as model-generated output.

## Working agreement
At the end of each phase: list files created/changed, requirements covered, exact test commands and actual results, known limitations, and next phase. Keep a short implementation status document. Do not claim a test or SDK operation succeeded unless executed. Never include application source code in the original specification files; place implementation in the proposed `src/` and `tests/` structure.

## Definition of done
All P0 requirements and acceptance cases in `docs/04-acceptance-and-demo.md` pass against the real Relate backend where applicable. The baseline graph is reproducible, persistent, and inspectable. The three consolidation examples and impact/retirement demos produce the specified outputs. A valid update changes graph results; invalid updates preserve the prior snapshot. A natural-language request produces a traceable plan, tool results, and grounded explanation. README contains setup and demo commands, data provenance, persistent store location, and honest limitations. The public repository and video are prepared separately by the user; do not publish or submit without explicit instruction.
