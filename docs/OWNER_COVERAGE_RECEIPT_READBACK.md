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
