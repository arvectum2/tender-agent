# Owner analysis append: prepared reference (source-only contract)

The ordinary owner chat can submit a bounded direct interpretation as before,
or exactly one opaque prepared reference on **tender_analysis_add_unknown**.
The latter is useful when typed evidence exceeds the chat transfer limit.
The write still uses the append-only owner authorization and canonical analysis
service; it grants no additional source, lifecycle, or contract authority.

A trusted local registrar, separately admitted by the deployment, calls
PreparedAppendCustody.register with the exact owner, qualified source packet,
deal and expected registry/analysis revisions, idempotency key, current
catalog/policy and a bounded expiry (maximum 24 hours). It source-validates
every typed candidate and writes immutable canonical bytes in the injected
private directory, without any database change. It does not accept a caller
filesystem path. The tool receives only the returned prepared_batch_id and
prepared_batch_sha256 along with the existing correlation, deal, expected
revisions and idempotency key. It does not receive file contents or a grant.

The commitment is the SHA-256 of canonical JSON for the safe manifest:
schema, batch_id, deal_id, expected_revision, expected_registry_revision,
payload_sha256, scope_sha256 and ordered unique field/item targets.
The private scope separately commits the organization, actor, idempotency key,
catalog, policy, registration and expiry. The consumer requalifies source
evidence and verifies the exact target list and immutable history under normal
transaction/CAS locks. A successful response contains the safe manifest
so the gateway can independently verify the request hash and that changed
targets are a unique subset. It never treats source interpretation as verified
legal or contractual facts, never overwrites existing or historical facts and
never starts AWM, bidding, or lifecycle actions.

Before first use expired, unavailable, changed, cross-scope or stale records
fail closed with no claim. After an exact successfully committed request,
the immutable mutation receipt supplies the original safe manifest/events
even if the prepared packet has expired or is unavailable. Current readback
is separate. An exact retry and a distinct stale concurrent request cannot
duplicate events. A no-change key remains durably bound, with no domain event.

Direct request serialization remains the legacy canonical shape. A coordinated
catalog/policy activation may retain a separately pinned, exact prior approved
policy solely for existing direct receipt replay; the old policy is never
admitted as a new write grant. There is no automatic deployment, policy or
artifact creation. The deployment and any real packet registration require
separate reviewed scope. No schema/DB migration is required by this source seam.
