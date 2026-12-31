# Inert READY successor preview — 31.12.2026

Source-only follow-up to independent requalification source GO
`4d84b2906d3bb3eb00f3763d88b093d3261b8e7f` and actual inert proposal
receipt 4954e5d226f06cfb7769d9215314cada800d78c065eceb9e706db578035b1b0c.
No live mutation, collection, scheduler or approval creation.

`ready_successor.draft` consumes exact old HOLD, journal intent, terminal,
local proposal and seal bytes; returns a private-review packet explicitly
INERT_NOT_AUTHORIZED. Scope unchanged: 16 cells, dates 29–30 Dec, region
77/78, 48/day including 5 already used on 31 Dec UTC (43 remain), >=30
minutes, max 2 GETs/tick, 16 archives/cell, cutoff 02.01 00:00 UTC; no
relist/replay. It permits only READY→VERIFIED for the exact proposal's
cell ledger, not any other claim or coverage change. At/after cutoff it
refuses rather than extending dates. Current old HOLD/terminal remain
authoritative. A draft is not authorization to collect or publish.

`verify_staged_queue` performs native local full XML/blob readback of an
already created separate successor queue; no writes. It requires disjoint
old/new roots, exact staged plan and ledger, all 16 expected rows, exact
blob roster, exact completion seal, and before/after manifest equality.
Synthetic separate queue proof, with old HOLD boundary unchanged, verifies
4 groups / 1 pending / 11 missing, no provider calls. Denials: stale
cutoff, wrong pin, unexpected cell/blob tampering, reused live path.

Next separately approved step (not performed): preserve original home,
HOLD and all journal evidence; create private isolated successor stage
containing the exact copied queue, exclusive-create the independently
reviewed seal, and call the read-only validator. A new versioned
admission/registration must bind both old immutable history and this
stage, include prior daily tick count and exact revised source/cutoff,
and independently pass dry-run before owner approval. Existing finite
R3 scheduler cannot consume this draft or waive its HOLD. No manual
dispatch, duplicate listing, or provider requests during preparation.
Do not stage or activate if the owner has not approved the exact scope.
