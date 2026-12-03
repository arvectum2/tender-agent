# TA-007 — SIBUR source and indexing reconciliation

Status: closed (documentary acceptance only); not execution admission. Existing scope: TA-SIBUR-GEH-CLOSURE-20261123; #527/#686.

## User outcome
Produce a reliable source-to-index coverage ledger for business prospecting.

## Scope and limits
Freeze a read-only snapshot of existing archive/working IDs and eligible indexing queue; resolve existing queue or explicit blockers within that frozen cohort.

## Non-goals / dependencies
No duplicate worker, unrestricted crawl, mass import or changes to source permissions.

## Acceptance and Definition of Done
- TA-007-AC01: Recompute archive and working unique-ID counts and set difference with timestamp and source hashes; distinguish excluded, duplicate and missing.
- TA-007-AC02: Reconcile every frozen eligible file to indexed/pending/blocked state with DP identity and reason; completion requires zero unexplained residuals, not a claim of complete market coverage.
- TA-007-AC03: Verify one existing worker and admission; sample ten existing indexed originals (or all if fewer) for source SHA/chunk provenance; all sampled bindings match. Record #686 separately if unresolved.

All required criteria must pass with exact source commit, artifact SHA256, receipt reference, verifier and review decision. A blocked or UNKNOWN required criterion cannot close the stage. Use existing canonical checkpoints and approvals; no new authority. Freeze scope before execution. Record residual demand at closure; create successor only after review.
