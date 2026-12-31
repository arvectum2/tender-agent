# DTR finite collector: local journal repair and native readback

Observation: 2026-12-31 11:25 MSK, read-only. This is finite archived
coverage, not current-market confirmation, legal eligibility, a tender
decision, or an AMC rollout.

## Native repair

* Twelve earlier scheduled windows exited EX_CONFIG before collector
  spawn: launchd could not open stdout on the external disk. No earlier
  journal/provider attempt was replayed.
* Owner-approved 08:46:12 MSK switch changed **only** the two stdio
  paths to protected local logs. All 96 calendar slots, collector
  arguments, admissions, quotas, cutoff, previous evidence, and the
  existing no-RunAtLoad policy remained unchanged. Independent
  post-install readback: idle/runs 0, no manual launch or request.
* Exact prior plist 11a1dc6293aa193d21b51d9fac5e5da76af1738ddf4dc31b48185f223bdc43ef,
  live R3 plist db792995fe7c660441ba1f811b58eb84b497d9ab64105c95c8bc0487f96dd8d1,
  activation terminal 5604da508fd567a67ec6b35cbb91359cff8fda7d58273782f3a8b3dee9f4b90e.
  Collector source remains 8a297e9e3f67293ae9b79e3d7a3acb1b1c957b34.

## Actual scheduled output

* R3_LOCAL_STDIO observed 5 native runs and 3 qualified journal entries;
  last run exit 0, last attempt PASS at 11:04:38 MSK, no HOLD/STOP.
  Do not treat the native run count as the number of provider attempts.
* Finite 16-cell scope: 2 VERIFIED, 2 PENDING, 12 MISSING; 13 verified
  archive members of 18 currently listed, 5 pending. 1,253 archived XML
  in these 4 observed cells (789 prior seed + 464 new); no rejected
  members in these 4 cells. Pending/missing are not evidence of an
  empty marketplace. The day cap remained 48 with 3 used, stock cap 2.
* Bound report 4d516803e78951d0d1db8ba7dffb41da464a52dcfa9b014062fd29d43ed26425,
  shortlist 07fe06f4e6e2291d3955593953adbd9c0006e71722a03ce2b162864a9fb31fb5,
  terminal adf9f5bcbc1cfe0db6b8bcf41917ce00824a35f9ab565e08aea07a9f66ed8cc9.
  Report status PARTIAL_OR_REVIEW. Its wider 2,545-document corpus and
  2,488 selected revisions are **not** the 16-cell figure. Do not add
  those totals or compare them as equivalent denominators.
* Bound active archive shortlist: 3 historical 44-FZ candidates,
  0 retained 223-FZ candidates. All three were already known from prior
  owner work; there is no newly actionable row in this exact shortlist.
  Archived prices/revisions/deadlines do not override a later primary
  document or owner decision. Live status, eligibility, cancellation
  scope, and market completeness are not verified.

## AMC next step

Execute the existing AMC finite-schedule read-side plan against these
actual pins: bind admitted finite producer, verify latest pointer and
immutable intent/result predecessor chain, reconcile the 16-cell roster
with actual member receipts, and verify report/shortlist digests before
render. Separate scoped coverage/shortlist from V5's held historical
snapshot and legacy run status. Show updated observed time,
2/16 verified, pending/missing separately, and deduplicated candidates
with no eligibility claim. Fail closed on drift, preserving dated
evidence; never infer an empty market. No second scheduler, fetch, DB
write, or registry merge is needed for this display. A separately
reviewed exact AMC candidate and owner portal GET acceptance are still
required. This document does not authorize deployment or source replay.
