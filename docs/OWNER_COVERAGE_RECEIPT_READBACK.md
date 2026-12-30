# Exact read-only owner/card coverage stream observation

Source-only internal service API `coverage_receipt_readback.py`. This is not
a mounted AMC/API/MCP route, not part of the sealed V4 UI package, and not a
new authentication or approval mechanism. No production read/write has been
performed with this candidate.

Use `get_coverage_receipt_readback(session, owner, request, catalog=..., now=...)`
inside the normal service's authenticated owner-scoped **fresh read
transaction/session**. Pass the existing server OwnerPrincipal, never a
principal reconstructed from request data. The request is strict typed:
correlation ID, exact deal ID, optional expected registry revision, analysis
revision, coverage revision, receipt count and ordered receipt-chain SHA.
No user-supplied owner or path, no credentials, authorization token, raw
SQL or raw receipt body. Non-Arvectum, non-owner, absent/deleted card and
wrong scope are denied by the existing principal/anchor guards.

The service reuses the existing canonical analysis read and coverage
`_stream` chain validator. It checks the complete stream twice and finally
rechecks registry/analysis heads, archive state and tail; no lock or
mutation, no autoflush, reject dirty/pending sessions. A concurrent change
is a hold, not a false stable observation. It is not safe to invoke inside
a previously used write transaction; the caller remains responsible for a
fresh read-only session. Reading does not guarantee the stream will remain
unchanged after response.

Returned metadata only:

- Exact organization / deal / catalog and current registry/analysis revisions.
- Current coverage revision, receipt count, first and tail receipt SHA.
- Domain-separated SHA over requested deal, canonical organization, and
  ordered validated receipt digest list. Compute the expected commitment
  from the independently pinned list with `ordered_coverage_receipt_digest`.
  Same prefix, reordered hashes, or additional no-change receipt differs.
- Actor-binding equality to authenticated current owner across **all**
  receipts. No actor ID or actor digest is returned. An empty stream is
  NO_RECEIPTS, never actor equality; mixed actors/other actor are mismatch.
- Explicit expected-revisions/count/chain equality booleans and
  NOT_REQUESTED, EXACT_MATCH, MISMATCH, or ACTOR_UNPROVEN. Even an exact
  metadata match is read-only and not write authority.

For the inactive Positive18 package, compute expected chain digest from its
19 ordered historical coverage receipt hashes, expected registry 2/analysis
170 (from its exact sealed plan), coverage revision 19 and count 19. This
is only an example of how to form a future read request, not a claim of the
actual current stream. A future authenticated native preflight must obtain
a new EXACT_MATCH, nonarchived card, and all-receipts-current-owner actor
match under the actual current scope. Separately requalify old/current
readback provenance, source and independent owner approval as specified in
the coverage requalification flow; canonical transactional write preflight
still must recheck the scope under its existing lock/authority.

Tests run on disposable DB only: empty stream cannot prove actor, exact
ordering, extra no-op receipt and stale revision mismatch, mixed/different
actors, malformed expectations, missing/cross-org/unauthorized card,
corrupt chain, dirty session, injected concurrent head/stream changes,
no raw actor/receipt body exposure, and typed result consistency.
Related suite: 168 PASS plus 8 subtests on Python 3.15.3; Ruff PASS.

## Native read adapter candidate

The optional native operation is `tender_coverage_receipt_readback`, using
the existing ChatTenderService and private signed AF_UNIX IPC lane.
The request schema is scoped to exact deal, correlation ID, optional
expected revision/count/ordered hash. It accepts no actor, owner,
credentials, approval grant, raw SQL or filesystem path. Existing
verified subject and arc:read scope resolve the existing server-bound
canonical owner. Wrong subject, write scope, non-null read grant and
invalid signatures are rejected by existing transport; wrong typed
fields fail validation. Read owner/card authorization is unchanged.

It is disabled by default in both dispatcher and IPC admission, and
fails before nonce reservation on a disabled transport. The opt-in
deployment flag is an exact boolean, permitted only in normal mode with
the pinned v1.2 analysis catalog; it cannot be enabled in the fallback
service. Once explicitly admitted, each operation runs the existing
PostgreSQL transaction-read-only guard even in normal mode, verifies
SHOW transaction_read_only=on and then invokes the canonical read helper.
Non-PostgreSQL or read-only verification off is denied.

Default legacy 13-tool catalogue remains byte/semantic identical,
digest `ac9b9665d881d8de0e0f743e1a938af0f2ca6e5cb9924499896fda329b86869d`.
The explicit server-only catalogue extension is 14 entries,
`a05954342c2ef14b28da7fb9d33fb3e0621423c440ebdd6d2390f4d34f568fab`.
Existing write catalogue and default append-policy pin are unchanged;
the new read operation is not a write/grant consumer. A future exact
admitted deployment must register the extension on the authorized
ARC gateway and enable the matching native service flag, preserve
the current write policy or obtain explicit separate admission for any
changed policy, and verify the actual PostgreSQL read-only transaction,
schema133, owner binding and response contract. There is no deployment or
new exposed ARC/AMC route in this source increment.

Synthetic signed Unix IPC tests create only disposable database rows.
Native code denies the SQLite test engine under its required PostgreSQL
guard; a test-only boundary substitute then observes a successful full
signed read against disposable rows, with SQL event observer showing
exclusively SELECT. The actual transaction guard logic is tested
separately using fake PostgreSQL connection success/off and non-PG
denial. Tests also check disabled default before nonce, malformed actor
argument, wrong subject/scope/grant, bad signature, unchanged tool
catalogue and no receipt changes. This is not a PostgreSQL live read.
Related suite: 209 PASS plus 8 subtests, Python 3.15.3, Ruff PASS.
