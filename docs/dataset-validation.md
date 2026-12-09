# Dataset validation record

Specification package QA — 9 December 2026

The supplied JSON files were checked programmatically before packaging. This is a dataset and specification consistency check, not an implementation test.

| Check | Result |
|---|---|
| Source manifest file count, record counts and SHA-256 digests | PASS — 13 files, 203 records |
| Unique record IDs and cross-file references | PASS |
| Unique mapping tuples and basic amount/weight constraints | PASS |
| Active and required integration counts | PASS — 41 active, 39 active required |
| Canonical projection count calculated from graph contract | PASS — 144 nodes, 306 edges |
| Baseline portfolio run cost calculated from source data | PASS — USD 4,580,000/year |
| Six impact reference cases, direct sets, required/potential sets and minimum hops | PASS |
| Candidate ranking, mandatory capability/control gaps, retirement blockers and financial calculations | PASS |
| CH001 change impact and invalid reference in CH_BAD | PASS — A12 impact 6 → 5; A999 does not exist |

No Relate database was created or executed, no application source code was generated, and no LLM or UI was tested. Graph counts are calculated expected values, not observed database counts. Codex must implement and run the actual integration and acceptance tests in the specified phases.
