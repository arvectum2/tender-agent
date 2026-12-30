# Review of a reported submission

The owner submission reconciliation helper is an **offline planner and
readback verifier**, not another write path or permission. It handles an
explicitly owner-attested submission where a procedure is uniquely recorded
in the existing owner register. It does not infer submission from a signed
contract, suggested price, procurement deadline, status in a tender feed, or
the timestamp of a chat message.

1. Obtain an authenticated `tender_search` for the exact procedure, including
   archived matches, and a separate `tender_get` of the unique identified deal.
   Compare organization, law, number, stable deal ID, revision and lot/identity;
   reject partial results, historical/cross-tenant ambiguity or conflicting facts.
   Explicit lot identifications are out of scope for this procedure-only helper.
2. Bind a reviewed owner's statement and immutable evidence pin using
   `OwnerSubmissionAttestation`. This is review data, not a grant. Keep any
   transcript, exact artifacts and preimage private. Preserve date/time, known
   or unknown offer, decision, outcome and handoffs. The only proposed change
   is `submitted: false → true`. An already recorded submission is a no-op.
3. Use `plan_owner_submission`. Its output is the canonical protected
   `tender_update` request, with `RECORD_SUBMITTED`, exact revision and an
   intentionally empty `submit` object. Omitting fields is not equivalent
   to passing nulls. The request must go through the existing native owner
   approval gate. No substitution of role, approval, tool or operation.
4. The admitted protected service stages the full recoverable preimage and
   immutable audit event before commit and independently reads both back. Use
   an independently held request SHA-256 and preimage-readback SHA-256,
   captured before approval, and pin a new correlation ID before issuing the
   fresh canonical `tender_get`. Use `verify_owner_submission` to confirm
   one event, exact next revision, verified preimage receipt and no other
   changed field. If missing/different/uncertain, stop and reconcile with
   `tender_get`/`tender_history`; never retry a mutation automatically.
5. For prior wins, review the separately bound signed contract or official
   final protocol and actual evidence of submission. Do not synthesize an
   owner decision or recalculate an offer from the awarded price. Outcome
   recording is a separate protected operation requiring the current revision
   and attribution to this participant. None of these steps activates AWM.

Testing should use synthetic isolated records and assert recoverable preimage,
immutable event, exact idempotence, scoped response and no AWM handoff. A
production result may be reported only after the admitted real operation and
readbacks; an offline candidate or an approval request is not a completed edit.
