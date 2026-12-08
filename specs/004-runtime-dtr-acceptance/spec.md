# TA-004 — Runtime / DTR / DP integration

Status: blocked; not execution admission. Existing scope: APR03/07; TA-EIS-COVERAGE-20261127; DP #133/#137.

## User outcome
Operator receives a verifiable daily result for both profiles, without confusing availability with quality.

## Scope and limits
One exact deployed baseline, next three normal scheduled daily cycles, one seven-day UTC metric window; no forced replay or new rollout.

## Non-goals / dependencies
Existing runner and DP diagnostic contract; no deployment, threshold relaxation or new worker by this spec.

## Acceptance and Definition of Done
- TA-004-AC01: Exact TA/DP runtime pins, DB schema and resource admission independently match approved release receipts; health and existing auth/preflight checks pass.
- TA-004-AC02: Three consecutive scheduled cycles have separate 44-FZ/223-FZ receipts and attributable counts, terminal state, duration and errors; zero unexplained FAILED or missing profile; empty results allowed with source proof.
- TA-004-AC03: Measure search and ingest separately for seven UTC days, report sample size/missing timing and existing targets (search p95 ≤1500ms, ingest p95 ≤10000ms); each has ≥40 observations, no hidden failures, no threshold change. If insufficient or RED, remain blocked; no production SLO claim.

All required criteria must pass with exact source commit, artifact SHA256, receipt reference, verifier and review decision. A blocked or UNKNOWN required criterion cannot close the stage. Use existing canonical checkpoints and approvals; no new authority. Freeze scope before execution. Record residual demand at closure; create successor only after review.

## Evidence update — 03 Dec 2026
Merged independent code GO on PR769/770 and main CI PASS at 3b2a9fbc; active 8e741462 unchanged. 03-Dec dual-profile receipts 44fz 19 manager-ready/1 failed, 223fz 0/3 analyzed, all three failed source acquisition. AC01–03 remain open; seven-day latency evidence UNKNOWN. No forced replay, fresh release approval separate.

## Owner overlay — 08 Dec 2026
[EIS-ACCESS-01 A/B/C/E (P0)](../../docs/roadmap/EIS_ACCESS_01_2026-12-08.md) links planned/active extensions to this existing track. Keep existing SOAP First owner and AC01–03/T01–04; no forced natural-cycle replay or relaxed SLO. XML bounded GO, listing independent pending, operational NO-GO. New scope is not executable admission; follow overlay dependencies and native checkpoints, no duplicate owner/task.
