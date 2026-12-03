# TA-008 — GEH retained document recovery

Status: blocked; not execution admission. Existing scope: TA-GEH-IMPORTER-REPAIR-20261127; ba035a04; 8129cf9f.

## User outcome
Resolve the existing OCR failure and validate the next bounded archive stage.

## Scope and limits
One synthetic PNG engine acceptance, one retained OCR candidate after reconciliation, next approved three small archives only.

## Non-goals / dependencies
Preserve inflight, exact host/source pins, normal admission and all leases. No replay of stages 01/02, no deletion, production write or historical download sweep.

## Acceptance and Definition of Done
- TA-008-AC01: Actual synthetic PNG OCR meets existing candidate criteria; format bound to source and engine receipt; failed-attempt reconciliation tested before retained retry.
- TA-008-AC02: After admission, one retained PDF receives a valid source-bound OCR review receipt or remains BLOCKED; no overwrite and no invented text.
- TA-008-AC03: Next three approved archives processed once with immutable receipts; independent reconciliation of originals, outputs and counts; all three extracted or explicit unresolved blockers. No claim that remaining 94 or 646 errors are closed.

All required criteria must pass with exact source commit, artifact SHA256, receipt reference, verifier and review decision. A blocked or UNKNOWN required criterion cannot close the stage. Use existing canonical checkpoints and approvals; no new authority. Freeze scope before execution. Record residual demand at closure; create successor only after review.

## Evidence update — 03 Dec 2026
PNG/stdin exact synthetic transport accepted; deskew holdout 6/7, automatic deskew rejected. Retained inflight unchanged, old retirement/retry separately gated. PR765 and existing OCR host successor require exact residual review; no additional worker or live processing.
