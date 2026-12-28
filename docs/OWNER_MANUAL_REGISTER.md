# Owner manual tender register (source contract)

This additive source candidate uses the existing canonical `deals.deal_id`.
It does not create a second deal registry, a SaaS case, an execution receipt, an
official outcome, or a signed contract. It is not mounted or deployed by adding
these files. The existing discovery/official workflow paths are unchanged.

## Typed owner register
- Keep an immutable owner-assigned manual identity when authority, procedure or
  lot is unconfirmed. `reported_procedure_id` and HTTPS source locator are
  editable owner assertions, not identity proof. A confirmed source identity
  needs authority, namespace, native ID and an explicit known lot/no-lot.
  Deduplication is by organization and exact identity, not title or number alone.
  Promotion of unresolved identity to verified source identity requires a
  separately reviewed reconciliation preserving the original manual anchor.
- An existing unscoped deal may only be attached through a separately reviewed,
  server-supplied allowlist bound to the authenticated organization, with
  canonical title/customer preserved; otherwise a number-only match blocks
  creation for reconciliation. New manual deal/event IDs have collision-resistant
  `DL-M-`/`EVT-M-` prefixes, avoiding the legacy SELECT-max sequence race.
- Store NMC, owner's offer and explicit award amount as separate integer RUB
  kopecks. Unknown amounts and unknown actual dates stay null. Submission and
  outcome are owner-reported facts, not fabricated native pipeline transitions.
  Complaint status remains a separate fact; second place, loss and rejection
  remain distinct. Edits use explicit absent/null distinction and preserve an
  append-only request/result snapshot. Archive is reversible, not deletion.
- Authenticated owner context is server-supplied; command JSON contains neither
  organization nor actor. Every read/update uses that organization, one canonical
  deal can have one organization. Do not expose the legacy unscoped endpoints as
  an owner editor or use the private panel's identity without verified server-side
  principal mapping. No HTTP route or authentication bypass is introduced here.
- Caller owns a single database transaction; exceptions roll back the entire
  operation, including canonical deal creation, owner event and handoff. Mutations
  lock current register/deal rows and verify expected revision; unique event and
  identity constraints reject conflicting concurrent operations. On a DB uniqueness
  conflict, roll back, then resolve by the same idempotency key in a new transaction;
  never silently retry a different action. Exact replay returns original receipt,
  not latest state.

## AWM domain handoff
An owner-reported WON alone creates no intent. Only a separate explicit
REQUEST_AWM_PREPARE for Arvectum WEB_MAINTENANCE creates a durable
`AWM_PREPARE` intent. CREATE always creates no intent (including previously signed/executing
contracts); the deprecated request_awm_prepare field accepts only false. The UUIDv5 contract ID is a planned stable key from the agreed namespace
and compact JSON [organization,deal], not evidence of a created contract. The
payload carries exact owner event revision, owner provenance, title and buyer,
and contract price only when explicitly supplied (never inferred from offer).
Non-AWM/other organizations produce no AWM intent. A correction revokes an
unconsumed prepare intent or requests review for an already acknowledged draft;
it neither deletes nor modifies a signed/active contract. No site activation,
network request, bidding, signing, migration, workbook import or AWM write here.

The future domain adapter must consume the specific pending intent while holding
the same transaction locks, verify its canonical event and latest owner outcome,
create/reuse the AWM domain draft by organization/deal and acknowledge exact
contract key. Acknowledgment is an internal domain result, not an owner command.
Correction/review intents must never be sent through the ordinary create path.
The owner UI must distinguish pending from actual draft and actual contract
lifecycle. A separate private review must bind the authenticated owner principal,
activate the migration and adapter and approve historical import mapping.

## Required legacy boundary before activation
The existing unscoped Deal GET/list/PATCH and procurement portfolio aggregation
operate on all non-deleted canonical deals. They must not serve owner-private
manual rows or bypass their revision/audit contract after import. A private
owner audience alone does not solve the write bypass. Use a backwards-compatible
owner-register exclusion on legacy generic read/query projections and reject
legacy metadata writes on registered deals (redirect to scoped owner service).
Keep existing non-registered discovery rows and their workflow unchanged.
Explicitly review any legacy deal adoption/link before excluding that row from
the old unscoped views. Audit the other direct Deal queries (workflow, dashboard,
intake, commercial console and internal workspace) for private fields and
automatic NEW-state dispatch. Scope authenticated organization server-side;
do not introduce caller-controlled organization filters as authorization.
No production API mount, import or migration before this integration decision.

The separately callable handoff consumer uses current owner outcome, exact
canonical owner event and payload, row locks in the same order as owner CRUD,
one nested transaction/savepoint and typed domain acknowledgment. The optional
psycopg3 bridge is injected from separately reviewed AWM source, checks the
driver and active outer transaction, and does not commit or close the driver.
Replay of already acknowledged exact preparation returns the persisted receipt.
Pending preparation is revoked on material seed edit or archive; another
explicit owner request is required before new preparation. It is never dispatched from an unresolved/review/correction state.
A date-only owner fact keeps its literal calendar date; no timezone is inferred.
Owner audit reads are scoped and bounded to metadata, not raw request/evidence.


Historical workbook import preserves an immutable source snapshot/sheet/row
anchor with unique organization scope, separate reported ETP and EIS locators,
reported contract SIGNED/EXECUTION state and contract price. This is an owner
assertion only: do not derive actual submission, WON, signed AWM contract or
execution/monitoring from historical status. The exact historical workbook stays
private, and actual import remains a separately reviewed owner action.

## Exact one-time adoption of a legacy row

The ordinary mounted owner principal remains unable to attach old deals.
An individually owner-attested reconciliation constructs a separate trusted
`LegacyAttachProof` from the privately retained original workbook command,
exact canonical Deal preimage and a fresh full dependency census. Its digest
binds the source snapshot, sheet/row, original typed facts and idempotency key.
Only canonical title/buyer replace historical text; the actual old record and
all original source facts/bytes remain unchanged. A number match alone is never
an attachment approval. Any nonzero unreviewed linked relation blocks adoption.
The trusted one-shot importer must verify census completeness and exact current
owner approval under coordinated maintenance before constructing the proof;
this pure source contract does not itself attest database custody or authorize
production adoption. No permission should be added to the general portal.

For the reviewed DTR child family, legacy lists and stored actionable digest
exclude owner-managed canonical IDs without destroying original observations or
rewriting historical counts during reads; an explicit omitted-item count is
returned. Existing operational loops and targeted recovery omit those items;
a matching prior attached DTR identity (same registry, law, source and profile)
cannot create another automatic intake; unverified reported numbers or another
organization/law/source/profile remain independently evaluated. Retained rows still consume already-used
historical analysis budget, so moving a deal to the owner register does not
increase the old run's vendor allowance. Other legacy observations stay visible.
A native runtime backport, actual restricted-role importer and complete fresh
relation census/guard review must precede any such one-time attachment. New
ordinary manual records do not require a legacy attach proof.

### Chat history adoption is not a workbook import

`ChatLegacyAttachProof` binds the owner-reviewed history/individual message
source manifest, original typed facts and explicit exact canonical Deal
number/preimage, owner confirmation, and the complete private dependency
census. Unlike `LegacyAttachProof`, it requires **no** workbook origin and
keeps the exact chat evidence reference in the immutable CREATE event. The
normal principal remains attachment-denied; only a separately admitted
server-side maintenance import may construct this proof. A known order
number alone never changes ownership. No guessed source identity, worksheet
row, or submission evidence is allowed. The existing record and all legacy
history are retained, not copied or deleted. Chat adoption excludes exact
attached DTR scope using the immutable explicit CREATE attachment event;
unlinked/manual reported numbers alone still do not suppress discovery.

The separately reviewed decision-record dependency is admitted only with
legacy decision readers, pilot evidence, Workspace reference, mobile/push,
portfolio/commercial and CEO mutation paths excluding registered owner deals.
Any other nonzero dependency remains an independent adoption blocker. Actual
one-time import still requires exact per-deal fresh census, explicit owner
context/confirmation, native reviewed runtime guard and controlled maintenance.
