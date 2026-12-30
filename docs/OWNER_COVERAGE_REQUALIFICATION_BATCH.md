# Positive coverage requalification: staged exact batch

The internal source-only coordinator stage_requalification_batch is
not a transport endpoint or authorization provider. It consumes a
separately admitted exact batch manifest and already admitted immutable
new positive review receipts from one deployment-held
PositiveReviewResolver. It never creates the approval, independently
approved review records, or a resolver's list of admitted digests.

The existing apply_coverage_review remains the sole writer. A canonical
owner-anchored caller owns a fresh outer transaction. Before staging, the
coordinator validates an exact independently approved aggregate manifest,
current registry/analysis/coverage (ordered receipt chain, revisions,
count, actor) and active card under the same existing owner-anchor lock.
It matches each historical coverage row to its exact historically admitted
review receipt/target. All row preimages are server composed; each new
record must match the exact fresh target and plan, new source scope,
independent acceptance and owner-authorization pins. Prior approval and
source-scope receipt cannot be recycled. Every row must pass independent
historical/current readback and source proofs, new admission checks, the
existing canonical coverage projection, and existing per-command
authorization before any row is staged. The old stream and batch approval
are checked again. Then call existing apply_coverage_review for each
sequential command with a batch/receipt-bound idempotency key and recheck
authorization. No duplicate/replayed or no-change row counts as a new
review. The nested savepoint rolls back all staged rows if any denial,
conflict, unexpected result, changed prefix or final recheck fails, even
if the outer caller catches the exception. The caller still must commit
the outer transaction once or roll it back. No automatic retry after an
uncertain commit; an exact fresh native readback must independently
confirm the outcome.

The read-only coverage preflight in the new outer transaction occurs
before any stage, not in a previously used transactional session. It is
an additional guard, not a substitute for independent actual read-only
native verification. Source-only code has no ability to authorize a
production deployment.

## Actual inactive Positive18 plan (unchanged)

Exact existing inactive plan SHA-256
a889206f57b52c25666c54517b781d7ae72906602531d14147654fc80c0219ff,
18 unchanged historical fields (3 positive mapped facts, 15 unknown
scalars with qualified positive conditions); changed uptime field is
excluded. This package contains no valid new receipts or grant. Its
expected registry 2 / analysis 170 and 19 ordered historical stream pins
are preconditions, not a claim of current canonical coverage stream.
Existing native receipt adapter is separately admitted source only, not
integrated into sealed V4.

Future exact steps, subject to the established approval and acceptance
process:

1. Independently accept and admit the precise current native read and
   coverage requalification source composition. Obtain the current
   canonical coverage receipt readback via the authenticated native path:
   exact expected registry/analysis, coverage revision 19, count 19,
   all historical receipt digest chain, same actor, not archived.
   Establish historical and current exact typed readback preimage
   provenance and current source scope through server composition. If
   exact stream, source, actor or registry/analysis differs, stop and
   prepare a new plan; no silent rebind of an approved package.
2. Independent acceptance reviews exact inactive plan and fresh source /
   actor / stream proof. One actual scoped owner decision may approve
   this complete **18-field** package. Bind the approval to the sealed
   inactive plan plus independent/source acceptance pins (not the
   eventual manifest's hash containing the future approval digest).
   No circular approval hash and no reuse of the old Positive19 marker.
3. Through sanctioned private review custody, derive exactly 18 new
   records from the approved inactive templates and independently
   established source-admission, owner-authorization and
   bundle-independent-acceptance pins. Preserve original semantic review
   timestamp, fact, condition, mapping and exact original refs. The new
   canonical actor/target and per-field plan commitment must match.
4. The final typed manifest is a deterministic post-approval commitment
   over the inactive plan, source/acceptance/owner pins, old stream
   exact ordered digests, current registry/analysis/catalog/source and
   exactly 18 target/old-review/old-coverage/new-review/field-plan/
   preimage hashes. The authorize_batch server callback verifies
   that derivation against actual new owner approval and exact source
   admission; it is not a transport argument or self-issued grant.
   Keep all old receipts. New resolver admits only these exact new
   record digests for the canonical actor. authorize_review derives
   exact command checks from the established batch authorization, not
   eighteen independent owner clicks or a broader authorization lane.
5. The caller stages and commits one outer transaction as above.
   If all guarded conditions hold and all 18 committed reviews are new,
   expectation is coverage revision 37 / count 37, old prefix unchanged,
   exact 18 new receipt hashes and target identities, registry 2 /
   analysis 170 and all facts/lifecycle untouched. Fresh independent
   canonical readback must confirm; no production action in this source
   package.
6. The AMC read-side current Positive18 resolver must be separately
   admitted before expecting current reviews to appear. Existing old
   Positive19 read binding admits only the historical 19 and cannot
   make these new receipts visible by itself. Coordinate a separately
   accepted read overlay with A5 after V4 R1, preserving historic
   records and leaving changed uptime unadmitted until its own
   substantive review. The 15 qualified condition scalars remain
   UNKNOWN; this is not a mass verification promotion.

Tests use a disposable canonical database with two synthetic historical
reviews and a real owner lifecycle revision change in that database.
They verify exact staged/committed prefix, independent readback, stale
stream/registry/duplicate targets/changed fields, distinct new authority
pins, no rejected prevalidation reaching the writer, rollback when the
second write fails even with a caller catching the exception, explicit
outer rollback and denial without separate approval. Related suite:
217 PASS plus 8 subtests on Python 3.15.3; Ruff PASS.
