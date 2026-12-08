# TA-006 — EIS original recovery

Status: blocked; not execution admission. Existing scope: APR03B; #679; TA-DTR-IMMUTABLE-PREWRITE-20261125.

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

## Evidence update — 03 Dec 2026
235 verified chunks retained. Final v2 timeout receipt shows SIGKILL at 1800.072s, no report, independent failure reconciliation pending. AC03 remains OPEN; historical recovery authority exhausted. PR770 merged code GO, not authorization to reuse old plan digests. Resumable generation design only; no replay or business write.

## Owner overlay — 08 Dec 2026
[EIS-ACCESS-01 D/F (P0)](../../docs/roadmap/EIS_ACCESS_01_2026-12-08.md) links planned/active extensions to this existing track. Keep the exact five-target scope and AC01–03/T01–04, old grants exhausted and remaining AC03/authority gates open. General reuse audit is a linked extension, not reopening or enlarging historical recovery; F gated by E and separate owner decision. New scope is not executable admission; follow overlay dependencies and native checkpoints, no duplicate owner/task.
