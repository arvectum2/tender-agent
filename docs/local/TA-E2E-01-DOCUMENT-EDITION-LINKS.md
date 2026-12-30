# TA-AMC-END-TO-END-01 — exact original reuse across notice editions

Candidate migration `134_document_edition_links` follows
`133_owner_coverage_stream`. This is **source-only**. No production schema,
data, service, backfill, or registry was changed.

## Data contract

One existing `procurement_tender_documents` row continues to own a tender's
original file, SHA-256, extraction, chunks and existing history. Its unique
`(tender_id, sha256)` remains unchanged. A new append-only association
`procurement_document_edition_links` has a composite foreign key to that
existing unique pair; it cannot point to another tender's same hash. A
retained public page SHA foreign key identifies the exact source-page artifact.
Both are RESTRICT, not cascades. The unique per-tender edition/attachment keys
avoid duplicate links. The original row's previous UID, names, revision,
processing evidence and chunks are not rewritten; historical unbound rows
remain unbound.

An approved internal acquisition consumer must supply separately held
document-page and binary receipt SHA pins and exact observed binary bytes.
`edition_inventory` uses the stock 44-FZ active-notice parser; exact page,
registry, versioned official URL, publication timestamp, and all selected
attachment UID/URL/name descriptors are bound. Auxiliary publications and
unknown/ambiguous source/edition never prove completeness. `record_reuse`
re-verifies the scope and bytes of the previously registered page artifact
and canonical original beneath the approved source root before linking.
Same SHA across different observed notice editions links without duplicating
the original. Same edition/attachment with different original or manifest
holds, never merges or changes the first receipt. Exact original receipt UTF-8
is retained in the association (bounded strict metadata, not raw document).
Identical later observations can reverify and reuse the first immutable
association. Source time is observed evidence, not proof of current freshness.

No public API route, scheduler hook, new provider, direct SQL tool, or
automatic source authorization is introduced. The legacy ingestion API
continues fail-closed on conflicting revision metadata. Before any live
connection, the approved acquisition producer must emit the bounded exact
`ta.eis-attachment-observation/1` receipt and store the exact public page;
the existing DTR and canonical acquisition caller must explicitly route
same-byte edition observations to this association. Current native producer
does not yet emit that receipt. Final-analysis selection must resolve the
admitted edition's associations, not union historical document sets. No
backfill can infer attachment ownership from filenames, equal hashes alone,
or unverified archive/old DB status. 223-FZ stays separate and held.

## Deployment and rollback gate

1. Source independent review: pin and verify current producer, migration
   head, canonical schema and read-only link consumer. No production action.
2. Native PostgreSQL 19 disposable previous-revision upgrade, exact links
   and failure/separate-tender counterexamples, concurrency/idempotency,
   schema and rollout compatibility. Then obtain approved backup/receipt.
3. Apply additive empty schema only in a controlled window: migration
   takes ordinary catalog/FK locks on two referenced tables, does not
   rewrite old rows. Existing code can keep reading the old schema; the
   new model must not be used until schema verification.
4. Install independently accepted producer and edition-specific downstream
   consumer together. Start with bounded explicit observed inventory
   and verify read-back. No synthetic association in the working registry.
5. Rollback new runtime first. Downgrade requires an online PostgreSQL
   transaction and exclusive table lock; it is allowed only when the new
   table is empty. Once a link exists, preserve it and repair forward.

Synthetic tests exercise two editions/same bytes, exact retry, wrong
edition, SHA/length, malformed or unbound receipt, missing source page,
tampered original, migration from representative predecessor tables,
composite FK isolation, no source cascade, and refusal of offline/SQLite
downgrade. PostgreSQL SQL generation was executed in offline dialect mode.
A local pre-existing test-runner image was subsequently located.
Native PostgreSQL 19.0 disposable migration smoke passed, using
`scripts/acceptance/check_document_edition_links_pg19.sh`; no network,
no host ports, read-only image and migration bind, tmpfs cluster only.
Representative previous rows unchanged. Actual PostgreSQL composite FK
and uniqueness, RESTRICT deletion on both referenced sources, allowed
empty downgrade, and nonempty downgrade refusal verified. The runner's
Python is 3.12.16 (host application tests use 3.15.3). This is a focused
migration smoke, not a full production schema or concurrent integration
test.
