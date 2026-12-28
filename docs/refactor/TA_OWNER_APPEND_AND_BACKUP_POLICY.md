# Owner register append-only and protected replacement policy (source-only)

No ordinary request gains new authority from this implementation. Existing 13
ARC tools, exact one-shot native write grants and authenticated owner/tenant
binding remain unchanged. The separately staged three-operation append
interface needs explicit reviewed private policy custody, an independent
private key/socket/nonce boundary, existing owner authentication, and a
coordinated release. It never fabricates an approval, changes platform
confirmation behavior or treats an OAuth bearer alone as standing consent.

- `tender_create_append_only`: new neutral owner-reported exact procedure ID
  and stable source locator; existing deduplication/identity lock; no native
  identity assertion, attach, lifecycle, submission, outcome or handoff.
- `tender_add_missing`: all explicitly supplied fields must be currently and
  historically null within the owner's exact locked record; no lifecycle or
  identity changes, cleared old values, archived rows or handoff involvement.
- `tender_analysis_add_unknown`: existing source-qualified exact line evidence,
  inferred/unverified only; absent current and historical field occurrence,
  same-item identity, current registry/analysis CAS. Identical semantic fact
  is readback with no new event even under a new idempotency key. Any conflicting
  stored assertion/override/explicit absence is protected review; whole batch
  validates before mutation. No provider calls or automatic owner decision.

The server verifies an independent, private canonical policy record hash and
owner reference, exact catalog and actor binding on every signed append request;
revocation/different bytes deny. Normal grants are not consumed by this path.
Append admission receipts bind exact request, actor, policy hash, original
before/after revision and immutable event IDs/pins in the same transaction.
Exact replay returns original receipt and current readback; changed body under
same key conflicts. No-op persists a receipt-only idempotency claim (before=after, no domain event or field change); exact replay preserves that claim and changed body conflicts.

## Protected mutation custody

Explicit `require_preimage_backup=True` on the existing normal service does not
replace its native authorization. For an existing-record write, lock the
canonical owner parent, verify expected registry/analysis revisions, capture
old recoverable facts, title/customer, archive status and handoff state (and
for analysis the entire bounded field/override/extraction image). Store and
flush the private snapshot and exact content SHA in the same existing DB before
applying the domain operation. If storage, hash, revision or receipt binding
fails, the transaction cannot commit. Commit and read back both the actual
old bytes and immutable domain events; report VERIFIED only then. No secret or
private snapshot leaves the DB via the owner chat response. Exact prior historical operations without a pre-policy backup can return their immutable domain replay and current readback, marked HISTORICAL_UNAVAILABLE; never create a new mutation or invent backup. Uncertain or incomplete history is held. Archive and restore retain the existing grant; physical
delete is not exposed. Any later restoration of old values is a new explicitly
approved protected mutation, not implicit rollback or raw SQL.

Migration132 is additive after131; no current role, schema or data deployment.
New private evidence tables require only separately reviewed SELECT/INSERT
permission for the existing restricted writer, never UPDATE/DELETE. On
activation all mutation entrypoints (including AMC and other approved writers)
must use the protected/append policy; old unguarded binaries must not remain
writers. Fresh backup, coordinated writer pause and actual owner authorization
are required. Downgrade132 refuses if any evidence row exists; after any
successful or uncertain mutation preserve the new schema/history and repair
forward or independently qualified read-only fallback, never destructive
restore. Existing live schema130/catalog145 and native approval paths unchanged.

## Existing AMC owner form adapter

`owner_ui_policy.stage_owner_ui_registry` and `stage_owner_ui_analysis` accept
only the already authenticated canonical `OwnerPrincipal`, a typed domain
command and caller-owned transaction. No synthetic ARC grant. For a neutral
manual CREATE or explicit missing-field addition, the trusted deployment-held
append policy must match actor/org/catalog; history and CAS are checked again
server-side. The existing owner-form POST is still the deliberate action, not
an extra approval. Protected existing writes retain their owner confirmation
and stage the recoverable preimage and receipt before mutation; source analysis
owner override only comes from an actual owner form, not from a model.
`REQUEST_AWM_PREPARE` may return only the existing explicit original PENDING
intent; caller owns the existing same-transaction AWM consumer and rollback.
No other command invokes it. After commit, `verify_owner_ui_readback` returns
actual current revision and receipt-backed preimage state; exact pre-policy
replay is marked historical unavailable without a new mutation. This source
adapter is not a mounted route; actual AMC composition must be independently
qualified and owner-approved before enabling the new policy.
