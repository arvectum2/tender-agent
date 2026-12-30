# Read-only owner result watch

This queue is for the existing canonical owner register (Spec016, lifecycle
review) and does not replace the native M-036 post-submission tracker and
M-037 outcome intake. Those native services require a saved execution set and
have mutation/notification side effects; no execution set is fabricated for
a manually reported historical submission.

- A trusted caller requests `tender_list` by ascending deal ID with
  `include_archived=true`, follows every cursor and provides the exact bounded
  pages. The queue checks counts, order, cursor and uniqueness. These reads
  are not an atomic transaction; the owner revision is exposed for later
  reconciliation. Only submitted, active, PENDING records enter the queue.
  Unsubmitted PENDING records are counted separately, not waiting for results.
- Existing `tender_market_candidates` provides an admitted **dated archive**
  and currently excludes passed deadlines. It is not an exhaustive result
  feed. A missing candidate is an unknown deadline/result, never a market
  absence claim. The adapter checks the 44/223 number, exact official portal
  URL, source report SHA and notice revision. An archived deadline remains
  archived even if recent. Use the existing approved source protocol/
  archive collectors for any subsequent read, not arbitrary URLs from an agent.
- Official result evidence may be supplied internally as
  `OfficialObservation` after independently admitted source/version/bytes
  validation: law, procedure, notice revision, stage, stable official result
  ID, observed time and source hash. This helper does **not** itself admit
  artifacts, assert CURRENT_VERIFIED, parse official protocols, or identify
  an application number as the owner's. It does not introduce a public API
  accepting these objects. A current-source adapter still needs separate
  acceptance; absence of such an adapter is not a verified result.
- A recent trusted current admission is ranked before archived evidence.
  Conflicting revisions, result IDs, duplicate procedures (including
  archived register matches), and explicitly identified lots remain review
  states. The one-hour freshness threshold reuses the existing admitted
  market read constant; stale current evidence is retained but no longer a
  current verified result.
- Review an exact official result through the existing typed owner domain
  only after independent participant/submission evidence and owner decision
  where applicable. No owner win/loss, decision, bid amount, ranking,
  submission, contract state or AWM work is created by this read-only queue.
  Prices or a signed contract are not used to infer a source application ID.
  Outcome updates remain separately protected, revision-bound operations.

Evidence from actual readbacks on 30 December 2026: 120 rows (3 archived,
8 recorded outcomes, 103 active PENDING not submitted, 6 active PENDING
submitted), pending-submitted queue 6. Four need identity review; two need
an official deadline. The admitted DTR observation for 0372200119126000028
is dated archive only (11 January 2027 10:00 UTC); that row was still recorded
unsubmitted at this readback, so legitimately absent from the result queue.
There was no provider contact or production mutation in this check.

### R2 detail qualification
The deployed tender_list summary omits the manual reported_lot. The queue still
counts submitted pending records without details, but attaches no official
source or protocol (including archived notice) unless an authenticated exact
tender_get agrees with all summary fields and explicitly contains
reported_lot=null. The collector holds the matching read requests and distinct
correlations outside this helper; missing, stale, conflicting or lotted detail
fails closed to IDENTITY_REVIEW. No public interface or production write added.
