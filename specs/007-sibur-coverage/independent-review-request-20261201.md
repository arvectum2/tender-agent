# TA-007 narrow independent engineering review — 2026-12-01

You are a separate model reviewer, not the author. Do not assume any author claim is true.
This request reviews queue candidate correctness and evidence scope, NOT full TA-007 acceptance.

## Exact source and boundaries
- ARC Mac mini checkout: `/Users/master/ArvectumSafe/worktrees/ta-sibur-queue-speed-20261119`.
- Base `2af672dcdc3970ff78634aa4c8326422e3385aad`; candidate `e179fc6cec280b44ecbc2081661785fded52194d` (published branch `fix/sibur-lineage-queue-20261201`). Read via git show/diff, verify clean exact pin. Main production checkout is stale/dirty; do not touch it.
- Spec and author checkpoint: `/Users/master/ArvectumSafe/worktrees/ta-roadmap-sync-20261130`, exact commit `c3522a2df8c2961d445a84d865f2176e63695fac`; read `specs/007-sibur-coverage/spec.md`, progress and `.agent/checkpoints/TA-STAGE-BATCH-20261130.yaml` at that commit.
- Existing relevant skills: `.agents/skills/pr-review/SKILL.md`, `performance-debug`, `tender-safety-review` in candidate checkout.
- Read-only document/code review. No live extraction, DB/index mutations, full-cohort profiling, resource-heavy jobs, changes to code, services, schedule, approval, claims or protected Skills. If reproducible checks cannot be executed safely under separate explicit scope, mark not reproduced. Do not print private raw original data or secrets. No secondary delegation.

## Questions to independently decide
1. Inspect exact full candidate diff, not merely final patch. Is set dedup order/identity equivalent for full nested lineage? Consider malformed/duplicate entries, alias paths, Cyrillic, numeric vs string identity, root/child relation and fail-closed behavior. Inspect all changed callers and test coverage.
2. Does check-only avoid ordinary queue/ledger publication and write-capable operations, including downstream helpers? Is SQL READ ONLY explicit? Separate source intent from sandbox enforcement and explain any race/timeout or residual control assumptions.
3. Does hashing the exact parsed receipt bytes preserve provenance and semantics? Does single lstat reject symlinks and nonregular files while keeping all selected original/root SHA checks? Identify any regression relative to baseline, no unrelated rewrite.
4. Assess observed evidence: 21 author tests, exact eligible A/B same ordered digest for 5215 roots/5219 receipts with 56928 DB rows, warm median 0.642->0.589s; cold/warm comparison confounded. Complete candidate plan29.715s, 10 new preflight selected, no publication. The actual plan was not persisted; its reported hash is not independent evidence of full old/new equivalence. Do not call SPEC007 closed: AC01/02/03 separate and ten newly planned files are NOT ten already indexed originals.
5. Return findings by severity with exact code location, reproduction or reasoning, proposed minimal repair, scope limitations. Give separate GO/HOLD for narrow source candidate vs actual stage/production. Identify precise evidence still needed for AC01-03. Explicitly state any test you did not run. Report directly in your separate chat; no writes required.
