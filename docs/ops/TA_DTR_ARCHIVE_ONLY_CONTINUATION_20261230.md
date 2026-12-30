# Exact archive-only continuation of the partial Moscow cell

R5 completed one listing and two verified GETs. Its one-use approval,
claim, dispatch, terminal, latest receipt and journal remain immutable.
The exact listing receipt ee8efa7793f23c0aa7ba9c73ab152cd958198c6b6dcc5fb0fff236e8edf9addd
contains eight distinct entries. Only entries 3–8 are unattempted.
Do not relist, replay the prior claim or activate the broader schedule.

Read-only authenticated local inspection showed PENDING 2/8, review0,
expired recorded0 and no provider pause. None of six private sealed
URLs exposed a recognizable declared expiry locally. Provider link
validity is therefore UNKNOWN, not proven current and not proven
expired; no HEAD, probing, network or token/URL disclosure occurred.
The separate exact proposed local maximum is one hour from the
listing intent, 2026-12-30T20:37:30.148305Z, earlier than the original
UTC cutoff. If a locally declared expiry becomes available it clips
the applicable batch deadline; expired/ambiguous data fail closed.

Ordinary fair stock selection selects another unstarted cell before
this pending EF cell. It is not safe to invoke the broad scheduler.
The narrow archive-only path uses an explicit exact selector under
the existing cycle lock, resource Governor, official transport,
child pre-byte deadline and per-tick budget. The worker requires
the exact existing sealed listing and next unattempted prefix;
missing listing, changed pins, retry/local/expired/review states,
new generations, and any attempt to POST/relist are rejected. Its
listing callback explicitly forbids POST. In archive-only mode a
recorded download error or partial archive stops further GETs.

The separate controller requires a new external owner/reviewer
archive-only grant for indexes 3–8, max three batches of two GETs,
zero POST, no schedule activation. It locks the original predecessor,
retained R4 home, original R5 home and new control home, verifies all
old terminal/claim/dispatch/journal and original verified receipts
and uses a durable separate one-use claim and per-batch intents.
After each batch, the exact archive receipts and new verified count
must match before the next bounded batch. A reduced resource cap,
expired window, error, new review/pause, uncertainty or stale preimage
stops the continuation, no automatic retry. No original result pointer
is overwritten. Only a separate terminal/report may be published
locally; remaining other cells are still unknown and not market proof.

No real continuation receipt or dispatch was created in development.
Synthetic regressions use actual stock child subprocess with network
denied and local verified responses (exact two GETs, no POST), and
prove missing/relist/alternate/retry scope rejection and stop-on-error.

### R2: fixed one-use control identity

Independent R1 review found the plan pin did not bind its canonical
control parent: a copy of the exact plan and admission in a disjoint
private directory could bypass a consumed claim after a pre-intent
failure. No R1 receipt or source action occurred. R2 binds the exact
absolute canonical control path and its device/inode/owner/mode in
the externally approved plan bytes. The reader rejects copied or
moved plans, and the same identity is verified under the control
pilot lock, before claim, for each batch and at dispatch. R1 dry
plan/stage are retained, not reused. A synthetic copied-plan
counterexample now rejects before any worker or claim action.
