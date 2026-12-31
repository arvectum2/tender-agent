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

## 14:06 MSK — local READY requalification, no successor admitted

Last successful observation 11:30:59 MSK: 3 VERIFIED / 2 PENDING /
11 MISSING, 1,308 XML. Natural tick 12:32:43 reached HOLD, observation
12:52:54, publication 13:14:12, later attempt STOPPED_OWNER_OR_REVIEW.
Old terminal `5ec054f0b92e1449b366ad25270a9354b8fc7f1b766d2979c5132c1ddec4b80e`
and HOLD `b07dca2a0c3396a2d6b0005297cdddab6f171bd449ad3fe4f7448a0c76f105de`
remain unchanged. Actual 3 VERIFIED / 1 READY / 1 PENDING / 11 MISSING,
1,312 XML. The last archive completed but the group seal did not; no
provider failure is established. Shortlist digest unchanged; no new
actionable bid.

14:06:38 MSK: source candidate
`4d84b2906d3bb3eb00f3763d88b093d3261b8e7f` (independent source GO)
performed full local read-only native verification of the exact READY
cell's 3 archives and 204 XML (0 rejected; 0.421 s). The inert two-file
proposal receipt SHA-256:
`4954e5d226f06cfb7769d9215314cada800d78c065eceb9e706db578035b1b0c`.
Proposed completion seal SHA-256:
`927380bed7b486847331cb602df473c66a1d1c80b5ec6e8601c0e908b72a108e`.
Current cell ledger
`85a694752661fd19dcc82a3e33b742b22b703ddd41dd79e5baa9c6938b0550b4`;
proposed seal-only successor ledger
`0b7b96405ae338d74451ec0da5a90db2bb7f6d5c01168e21bdb70fc298ab965f`.
No provider calls, no new dispatch, no old journal/HOLD mutation; live
seal remains absent and current cell READY. This is an inert actual
proof for independent review, not owner-authorized installation.
Only if separately admitted in a bound successor would the expected
result be 4 VERIFIED / 1 PENDING / 11 MISSING, same 1,312 XML.
Any continued natural schedule is another distinct decision, with the
original scope/caps/cutoff and prior tick budget preserved.

## Read-only ARC market and registry reconciliation, 31 Dec 2026

The ordinary `tender_market_candidates` read still returns the dated legacy
29 Dec archive (44-FZ 10/14 verified cells, 223-FZ 4/6; later attempt
STOPPED_OWNER_OR_REVIEW). It is not the newer finite AMC read-side and
proves neither current complete market coverage nor absence. Its one
returned candidate, public procurement 0372200119126000028, already
exists in the owner register, submitted / PENDING; no new candidate
or duplicate creation is indicated. Offer remains unknown.

The exact archived notice version 1 original (SHA-256
`d5f3c151351f42f9fefb9698335bbad266f98f685221e51cb255c109a8a4efd8`)
was read through `tender_source_documents`. XML maxPrice and currency
are 60000.00 RUB; the purchase object is 4 × 15000.00 RUB, total
60000.00 RUB; the contract guarantee is 6000.00 RUB. The exact saved
price-justification document (SHA-256
`8f3ac9ae0a354dc2d4f42f94154a80e598f4eeea7837a385519f7c6b9c531702`)
independently agrees in rubles (bounded text extraction, lines 49 and
51). Owner registry `nmc_kopecks=6000000` means 60,000 RUB, not
6,000,000 RUB. Archived XML collectingInfo/endDT is
`2027-01-11T13:00:00+03:00` = 13:00 MSK / 10:00 UTC. The inventory
records 5/5 advertised originals saved; full extraction and required
packet completeness are not certified. No current live status, eligibility,
new source fetch, DB mutation or provider request is established here.

## 17:43 MSK — actual inactive successor only, independently verified

Owner-approved one-shot inactive staging, operation
`1effc147-0ce2-4c98-8ab7-c0407be6603d`, exact script SHA-256
`05a7a08e1efd2cf81daab9ec3ad83aff867c5f2db2654cd5f73a75b589ea00f9`,
started 17:43:03, exited 0 at 17:43:14 MSK. Source commit
`f3154b32b8a997150ffdcb3c9d4f4deb3e654be0`, tree
`52511daf622c8adf3952e09abe2776a3e95c5672`.
Exact native recipe SHA-256
`eb963b1aeccdc4ea5b5f406a8edf80c3232e360ea2024c959b5e0a22fd7736c2`.
Actual inactive receipt SHA-256
`20e6742a2442f100465ab3b54ca48637af8f92c9077c091254bf7936cd17e64e`.

Independent actual read-only result **GO_INACTIVE_ONLY**:
- Exact old HOLD, terminal, intent/result history and old cell ledger
  unchanged; the old READY cell still has no completion seal.
- Exact new successor ledger and proposed seal
  `927380bed7b486847331cb602df473c66a1d1c80b5ec6e8601c0e908b72a108e`
  verified. 15/15 source and successor archive objects have the same
  verified SHA-256 and sizes (34,944,747 bytes in logical total), distinct
  inodes on the existing encrypted APFS carrier, one link each. Native
  CoW clone, no full-copy/hardlink fallback. Before/after independent
  read-only checks found unchanged old/new metadata identities; no
  credentials, source document bytes or private custody paths in Git.
- Inactive successor: **4 VERIFIED / 1 PENDING / 11 MISSING, 1,312 XML**.
  This requalifies one READY cell locally, not a new market search.
  The active old HOLD and incomplete-market status remain authoritative.
  No provider request, registration/admission, dispatch, scheduler
  activation, DB change, or live queue switch was made. The inactive
  stage carries no execution authority and does not extend the original
  48/day cap, prior tick budget, 30-minute interval, 2 GET/tick,
  16 archive/cell scope, or cutoff 02 Jan 2027 00:00 UTC.
  Any registration or subsequent scheduled execution is a distinct
  exact owner decision and independent acceptance.
