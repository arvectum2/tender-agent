# DTR R3: local READY seal proposal and bounded future diagnostic

Source-only candidate from actual R2 source commit
`8a297e9e3f67293ae9b79e3d7a3acb1b1c957b34`.
No live output or queue changes, no dispatch, no provider access or credentials.

12:32:43 MSK tick (terminal observation 12:52:54, publication 13:14:12):
the EZK cell 29 Dec / region 77 changed from PENDING to READY. All three
member receipt chains and blobs were independently matched (204 XML,
0 rejected); exact group ledger 5/5. No `complete-v2.json`: the producer
stopped after final archive receipt, before final local verified seal.
The exact supervisor reason was not persisted; no provider failure can
be inferred. Old HOLD and latest journal are retained. Market completeness
false; shortlist digest unchanged, three historical candidates, none new
actionable. READY is not VERIFIED.

`ready_requalification.prepare_incident` binds exact old HOLD/terminal/
intent and queue plan, confirms full ledger, uses the existing native
FullQueue XML and archive verification without URL decryption, generates
the exact canonical seal **bytes only**, plus old/proposed ledger hashes
and receipt. The source tree does not install a seal, run a job or clear
HOLD. In isolated runtime tests, an interrupted synthetic commit with
3 archives/204 XML yields an exact seal that the native store accepts;
wrong pin, malformed counts, altered blobs, extra/previous seal and
credential/provider invocation are rejected. Future grouped dispatch
diagnostic records allowlisted status/reason only, never raw exception,
URL or HTTP-success inference; retains original failure conservatism.

Minimal operational path (not admitted by this source commit):
1. Before the unchanged cutoff, separately approve a private read-only
   requalification of the exact existing bytes and independently accept
   the resulting proposed seal and full before/after ledger.
2. Prepare a separately bound successor scope with source, queue and home
   identities, prior HOLD/terminal/plan/ledger and exact seal proposal.
   Preserve the failed historical journal, original HOLD and original
   queue; on an isolated successor copy, exclusive-create only that
   seal after independent readback. Recheck the whole ledger; only this
   READY cell may change to VERIFIED, counts 204 and report/shortlist
   unchanged. Do not relist a started cell, retry a prior dispatch or
   silently skip the predecessor ledger check. No live apply entrypoint
   is in this candidate.
3. A separate explicit successor-admission change must bind that one
   local ledger transition and carry the previous daily tick count;
   exact protected preimages, independent review and owner authorization
   precede any natural registration. Preserve 16 cells, region 77/78,
   29–30 Dec, 48 ticks/day total across predecessor+successor, minimum
   30 minutes cadence, max 2 GETs per active tick, 16 archives per cell,
   same provider cutoff 2027-01-02 00:00 UTC. No manual launch or replay.
   If the cutoff has elapsed, retain dated evidence and stop; do not
   extend the scope implicitly.

A proposed seal is not a verified live cell, and source tests do not
constitute a successor admission.


IA narrow correction: exact actual started-cell directory roster must
equal the historical ledger before and after the local seal proposal;
unrecorded/missing/out-of-scope cells cannot be ignored. Recheck original
intent, plan and complete tick-name roster after verification, with the
old HOLD/latest/result unchanged. Extra initial or late cell and late
intent/plan/journal drift are synthetic fail-closed tests, not live changes.
