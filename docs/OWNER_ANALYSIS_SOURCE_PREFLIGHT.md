# Source-scoped analysis preflight (read-only candidate)

This developer diagnostic uses the existing direct AppendAnalysisRequest,
the existing qualified-document resolver and prepare_interpretation, and
the existing semantic comparison from the append policy. It is not an
alternate write service. Do not expose as a permission grant, enable a
production route, or use its output instead of the append service's
transactional revision/complete historical occurrence checks.

Input is an independently obtained exact current owner tender and analysis
readback or explicitly scoped projection, exact archive control, pinned
catalog and the deployment-held resolver. It binds the procedure-only target
and both revisions; multi-lot 223 procedure-only scope is held. Canonical
NMC consistency and direct archive date compatibility are checked. Proposed
date facts require the exact original notice leaf and raw text digest as
well as the qualified evidence record, not an unrelated document excerpt.
Naive local dates, missing date, future publication beyond observation, and
mismatched source revisions are not promoted. Non-date interpretations are
qualified for source custody but remain semantically UNVERIFIED.

It distinguishes an unstored scalar in readback, repeated address missing
from readback, semantically identical existing assertion, malformed
readback and stored conflict. Protected data is never replaced. The
returned private preimage contains the exact target rows, not just a hash.
It is not historical absence proof, a complete backup, or evidence of
permission to write. Store it privately, never in Git. All fields indicating
write authorization, semantic verification, server-history verification,
and mutation are false. A missing or stale snapshot requires a fresh read.

## Real held-case exercise

- Actual typed readback of the existing single website support procurement,
  274 field addresses, exact source revision. Preflight uses a private,
  explicitly scoped projection: three core scalar rows and the single target.
- Registry revision 1, analysis 169: proposed uptime requirement was
  UNSTORED_IN_READBACK, one qualified direct attachment reference, no NMC/date
  disagreements, semantic verification remains UNVERIFIED. Private preflight
  result SHA-256 `59ed73cd5bfcccfdd82b996900d64d3c705e7654cd6221e0fffc85a1153648ed`.
- Owner coordinator independently performed the existing typed append. A new
  typed analysis_get gave registry revision 1, analysis 170. This developer
  diagnostic then requalified the exact original interpretation at the
  fresh revision *without dispatch* and classified it
  SEMANTICALLY_IDENTICAL_IN_READBACK (one exact source reference, no holds).
  Private preflight result SHA-256
  `4e1106df3d6c65e78b891462390b81f2143cfc63688fc3ff4fa7529959648f09`.
  Existing field is KNOWN, INFERRED, UNVERIFIED; no promotion or second write.

Tests cover readback/request and original identity binding, stale revision,
zero-row forgery, existing/replay/conflict, canonical price inconsistency,
exact date value and source digest, 223 naive clock and multi-lot holds,
recoverable preimage and no write authority. The isolated suite ran on
Python 3.15.3 with 124 passing tests plus eight subtests across related
analysis and DTR projection tests. This does not prove a new production
preflight route or close AC17.

## R2 independent ambiguity hold and fresh readback

The procedure-only target cannot be inferred from omitted fields. The
canonical typed get must explicitly provide null `reported_lot`, null
`identity.lot_id`, null native/authority/namespace identity components,
false lot confirmation, and the NMC key (whose value may be null). Missing
scope fields fail closed; they are not equivalent to null. Eight targeted
regressions were added. Related suite: 132 tests plus eight subtests PASS.

After a separate owner-confirmed lifecycle recording, a fresh typed get
and analysis_get returned the identical owner tender at registry revision 2,
analysis 170, 274 field addresses, submitted=true, explicitly null lot
fields. Requalification of the same original interpretation at those
fresh revisions is diagnostic only: SEMANTICALLY_IDENTICAL_IN_READBACK,
one qualified source reference, no holds or archive disagreements, no
mutation. Existing analysis remains KNOWN/INFERRED/UNVERIFIED.
Private readback/preflight result SHA-256
`ed3e666b9c59435cfbc3c2f113616e90719e14c3166ff1f73a391c0e27a85131`.
This does not authorize a repeat write or alter the owner's decision.
