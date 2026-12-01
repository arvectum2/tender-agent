# TA-006 — EIS original recovery

Status: candidate; not execution admission. Existing scope: APR03B; #679; TA-DTR-IMMUTABLE-PREWRITE-20261125.

## User outcome
Recover the already identified five original documents without losing source identity or overwriting history.

## Scope and limits
Exactly the five identities in existing private recovery plan; no broad rescan.

## Non-goals / dependencies
Existing immutable prewrite verifier, source revision proof and approved one-document-at-a-time protocol; no blind retry.

## Acceptance and Definition of Done
- TA-006-AC01: Reconcile all five target identities with current authoritative revision, original byte hashes and existing private plan; explicitly record any source unavailable.
- TA-006-AC02: For each admitted target validate extraction/index and provenance, durable receipt and idempotency; original and historical records unchanged. Unavailable/failed remains blocked, not success.
- TA-006-AC03: Verify one affected report against recovered primary evidence and human decision unchanged; record coverage denominator 5 and evidence gaps.

All required criteria must pass with exact source commit, artifact SHA256, receipt reference, verifier and review decision. A blocked or UNKNOWN required criterion cannot close the stage. Use existing canonical checkpoints and approvals; no new authority. Freeze scope before execution. Record residual demand at closure; create successor only after review.
