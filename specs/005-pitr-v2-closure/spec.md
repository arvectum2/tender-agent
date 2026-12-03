# TA-005 — PITR V2 sequential closure

Status: candidate; not execution admission. Existing scope: APR03; b71ad46b; 9756e49; docs/ops/SSD_ROTATION_CLOSURE_SCOPE_20261129.md.

## User outcome
Verify the scheduled retention mechanism actually completes safely for both databases.

## Scope and limits
Next natural TA refresh, then one DP cutover and next natural DP refresh within existing approved scope.

## Non-goals / dependencies
Existing reviewed V2 and common lock; no forced backup, deletion, retention widening, or bypass of approved operational preconditions.

## Acceptance and Definition of Done
- TA-005-AC01: Reconcile exact TA post-cutover scheduled receipt, natural base refresh and durable retry VERIFIED against original source and hashes; no unexplained inflight.
- TA-005-AC02: Only after TA passes, verify DP preconditions and exact approved five-file cutover/rollback artifacts under common lock; otherwise HOLD.
- TA-005-AC03: Verify next natural DP refresh and retry VERIFIED, both services health and preserved source/restore receipts; distinguish bounded seven-day rehearsal from continuous retention.

All required criteria must pass with exact source commit, artifact SHA256, receipt reference, verifier and review decision. A blocked or UNKNOWN required criterion cannot close the stage. Use existing canonical checkpoints and approvals; no new authority. Freeze scope before execution. Record residual demand at closure; create successor only after review.
