# Historical recovery plan compatibility — 3 December 2026

Status: proposed read-only reconciliation protocol, not a new recovery grant.
Scope: F03-COMPAT, existing exact 44-FZ reviewed recovery chain. No historical
receipt migration, marker removal, replay, production reads of private
evidence, or authority creation performed during preparation.

## Why old plan hashes cannot be reused

The successor binds the verified original inventory to the analysis plan
digest, and checks actual original bytes on every scope verification.
An old digest without the manifest cannot demonstrate that the originals
were verified at historical admission. Recomputing it using the new schema
must fail closed. A digest alone never establishes owner approval or a
no-write outcome. Do not reinterpret or rewrite old receipts, journals,
markers, source fingerprints, releases, plan identities, or evidence files.

## Proposed separately admitted reconciliation

1. Pin exact historical target, release(s), plan digests, receipt and journal
   SHA256, consumption markers, original independent no-write proof and
   owner confirmation. Use the previously approved read-only evidence
   channel; no reconstruction by guessing. Preserve the entire chain.
2. Reproduce the historical digest with the historical exact code and
   retained facts in isolated read-only analysis. No old recovery command
   execution, no prior-release activation or live generation. If sufficient
   evidence is unavailable, HOLD. Historical digest equality is not proof
   of historical original-file integrity.
3. Under separately authorized read-only scope, reconcile existing item,
   deal, source fingerprint, analysis/history/report inventory, current
   original manifest and independently verified index against current
   source. Pin current release and manifest-inclusive plan digest. If
   evidence differs, is incomplete, or prior write outcome is uncertain,
   HOLD for independent reconciliation. Do not repeat generation.
4. Obtain separate independent verdict on historical no-write evidence,
   unchanged target, complete prior attempt chain, and current plan
   compatibility. The current implementation intentionally has no bridge
   for old digests. Do not manufacture a new receipt accepted by pretending
   that historical digests were calculated with the new manifest. If a
   transition is required, specify a separately reviewed versioned
   compatibility contract retaining both old and new identities, existing
   chain length, consumption semantics and no-replay bounds. No changes
   to v1/v2 interpretation. Synthetic positive/negative tests, CI,
   independent acceptance and exact owner approval required before use.
5. Keep existing pre-write, mutation-fence, backup/restore, resource,
   release rebind and human-control gates. A new authorization, if ever
   granted, is exact-target/plan/release bound and subject to existing
   consumption limits. Prior consumption cannot be undone. No additional
   attempt if the bounded chain is exhausted. No automatic migration or
   retry. Report independent findings and residual uncertainty before
   proposing a live operation.

## Current decision

Existing old receipts remain incompatible and untouched. No real recovery
is authorized. This document is a proposed sequence for reviewing the
compatibility issue; it does not implement or accept a compatibility
bridge and does not close the actual historical recovery task.
