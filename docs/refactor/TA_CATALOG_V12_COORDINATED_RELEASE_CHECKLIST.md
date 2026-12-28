# TA catalog 1.2 / schema131 coordinated release checklist

**Status: source-only next-package qualification; not an activation command.** Current live catalog 1.1/145 and schema130 remain authoritative until an exact independently accepted cross-project package is separately approved. No owner record, registered lifecycle, key, source credential, network policy or schedule is altered by this document. Inclusion in Git or passing tests is not owner activation.

## 1. Pin the release before requesting activation

- Exact canonical TA source/tree; migration131, old catalog SHA `d6be20c906b5acd4f74fcca6d56544430fa92fb85d90c16f8a24611f9cb70eeb`, new SHA `f170c8005753ee845edc63ae3f0d5212eedcec42be4077d55834f83ef00432a0`. Verify 145 unchanged ordered definitions and 30 appended IDs. Explicitly choose 1.2 only in the coordinated new release; no default switch just because newer bytes exist.
- Exact TA runtime/Python3.15.3, PostgreSQL19, authenticated transport, existing dedicated least-privilege DB role and owner/organisation identity binding. No scope or key changes. Tool schema retains 13 approved operations, adding only typed `RECORD_RANKING` and nested optional ranking payload if included in the owner-approved interface package. Old same-key/body replay remains available under the approved caller scope.
- AMC explicit version, exact pin, matched domain package and renderer/bridge for 175 definitions; signed model values, separate owner rank/competitor amount evidence and exact date or instant, review/unknown labels. No rank1→WON, competitor price→own award, AI recommendation→owner submission, question status→actual send.
- AWM mapper consumes the exact 175 source only within its separate prepared-WON admission contract. New fields context/review only unless independently approved mapping defines a gate; no automatic prepare, signing, activation or monitoring. Existing technical site visibility/jobs unchanged.
- Retain current145 release, prior service configs, source/manifest pin and rollback configuration. Independently accepted source and ordinary chat AC17 original-material/real-case proof are distinct; do not reuse sandbox evidence as actual production acceptance.

## 2. Non-production qualification and preflight

- Disposable PG19, real typed domain: old catalog, fixture decisions/overrides, old manual repeated items, structured source and qualified prepared batches. Apply exact migration131 transaction from schema130. Verify header revision/time, field rows, source/owner values, request/result hashes, lifecycle and owner event hashes unchanged except header SHA. Refuse canonical stored fields, wrong scope, corrupt/mixed catalog, missing event chain and new history on downgrade.
- Test exact old direct command with optional registry revision, old structured source batch and complete old immutable prepared plan; changed body/actor/tenant/deal/revision, missing/partial old batch fail closed with no new event. Current new-catalog readback distinct from historical receipt. Prove new write and replay without rewriting old events. Rank stage/mixed precision chronology, competitor price independent, date-only not timestamp, absent/contradictory rank UNKNOWN. Verify AWM/AMC independent read use, no activation.
- Production preflight only after exact owner approval: canonical/source runtime hashes, PostgreSQL19/schema130, existing role grants, catalog145 identity and all reader/writer dependencies. No schema drift or unrelated migration. Obtain private aggregate digest/count witness of owner registry, analysis revision/head/fields/events, owner overrides, lifecycle and handoffs. Use consistent supported backup/recovery with separately proven isolated PG19 restore. Never overwrite/delete sole copies, expose private rows or leak credentials. Backup existence is not authorization to restore over newer committed facts.

## 3. Controlled cutover (separate explicit owner approval)

- Quiesce all owner-registry/analysis writers together (ordinary-chat TA connector, AMC mutation path, prefill/other writers). No in-flight transaction, queued replay through mismatch window or second writer; single coordinated operator/lease, retain evidence and current AWM monitoring. Old binary may not write against migrated header.
- Under existing authorized DB migration role, apply **only exact migration131** online in one PostgreSQL transaction. Exclusive locks on three analysis tables, exact old preimage, only header SHA changes. No rewriting fields, audit events, overrides, fingerprints, lifecycle or timestamps. Old role grants unchanged. Failure before commit means transaction rollback, not an automatic request replay.
- Before any new writer: private postmigration witness same counts/digests/revisions other than SHA and schema131, all headers exact175. Bring matched runtime/config/consumer explicitly on 1.2; verify owner authenticated root/read/detail and tool schema, direct/anonymous denial, navigation, old card evidence and typed readback. Verify AWM technical monitoring intact. Don't claim real new write or ordinary-chat acceptance until observed.
- Resume one matched writer lane only after all participating read/write identities match. Runtime verifier and launch config must explicitly expect schema131/catalog175; prior default schema130/145 remains useful for old package, not a fallback assurance. No bypass of native approvals, no startup auto-migration.

## 4. Failure and rollback boundary

- Preflight failure: stop before migration. Transaction failure: old exact binaries/configs remain, verify schema130/data witness. Preserve all receipts; no direct manual repair SQL or automatic replay.
- After migration but **before any successful phase2 write**, keep writers paused. Downgrade only if exact migration preflight admits old fields and contiguous old-only event chain **and** independently checked canonical registry/events contain no new phase2 write or fields, including new optional JSON keys even when their value is null. Confirm unchanged canonical revisions, owner history, handoffs and artifact rows, no pending accepted request/uncertain commit, verified immutable backup and header-only migration. Exact prior config+old catalog recovery must be checked before renewed writer admission. Migration's analysis-only downgrade guard is insufficient by itself: the coordinated operator must verify this canonical/lifecycle precondition.
- After **any** new phase2 analysis event, lifecycle write, canonical attestation, or uncertain transaction result, no automatic downgrade/replay or old binary activation. Preserve new history and previous evidence; restrict writes if necessary and prefer forward compatible repair or separately authorized recovery plan. Never treat old backup restoration as routine rollback because it may erase committed decisions. Any data-loss/reconciliation scope requires explicit owner approval and independent evidence. No drop/delete/history rewrites or credential changes.
- Final report: exact old/new manifests, schema/catalog identity, old replay and new actual evidence, unchanged paths/source boundaries, explicit owner-approved exceptions and remaining ACs. Distinguish deployed 145 vs source-qualified 175 until actual coordinated acceptance.

## 5. Separate compatible TA read-only fallback (source boundary)

Use an exact schema131/catalog175 application, not the historical schema130
binary. `ChatTenderService(read_only_fallback=True)` requires the exact frozen
v1.2 catalog bytes and refuses write, source-identity and prefill authority
callbacks. The trusted deployment selects this mode; a tool request cannot
change it. The service exposes the same authenticated `tender.arc-ipc/1`
wire for the seven reads only, with owner/organization binding, signed
correlation, original scope checks and bounded responses. Every one of the
six writes is denied at IPC admission before approval validation or either
nonce/grant reservation, and at direct service invocation before command
validation or DB session access. Reads retain durable nonce replay protection;
DB reads explicitly set and verify a PostgreSQL transaction READ ONLY before
any domain query. Existing DB role/keys are not changed by this source.

A future fallback activation requires independent actual schema131+175 and
read-only readiness, an exact fallback gateway with no approval/review
listener, reconciled pending grants, and coordinated AMC read-only behavior.
Its deployment receipt must identify READ_ONLY_FALLBACK, the exact source,
role/binding, catalog, socket and admitted seven-read tool schema. No
promotion of a fallback to read/write, new grants, automatic retry or
schema downgrade follows from a successful read. A failure to prove this
matching boundary keeps mutation lanes stopped and history intact.
