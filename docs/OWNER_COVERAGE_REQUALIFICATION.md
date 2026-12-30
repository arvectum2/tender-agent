# Per-field requalification of historical positive review coverage

A review receipt is evidence for an exact target and historical approval, not
provenance that may be rewritten against a different registry revision.
Existing `coverage_service._compatible` already keeps an unchanged field
compatible across unrelated analysis events with the same registry revision.
Do not make it permissive for registry changes, discard old receipts, or
turn reviewed conditions into verified scalar values.

## Flow and trust boundary

1. Obtain exact old and fresh typed owner detail/analysis readbacks, the
   historical positive review bytes and SHA, and the matching committed
   coverage receipt SHA. Reject missing identity/lot/source-sensitive registry
   fields; source-sensitive fields must be unchanged. Compare the complete
   field row (fact, original source revision, extracted/effective references,
   override, actual field updated revision). Changed-away/back is changed.
2. Independently requalify every historical original-line reference using
   the existing held-original source resolver; match the same locator, text
   hash, original digest, and source revision. Do not use a local timestamp
   or an attachment inventory as a semantic review. Preserve original
   semantic review time.
3. A read-only offline comparison supplies evidence but not actor authority.
   The server-only planner additionally takes the actual authenticated
   OwnerPrincipal for the same historical actor, existing canonical
   coverage stream verification, independently validated historical
   authorization, and the current source verifier/index for the *fresh*
   target. Recheck both historical and current-source proofs after the read.
   The old approval must be verified as historical, not presented as current.
4. If exact field and scope remain unchanged, propose a new ReviewTarget
   and committed plan hash only when the existing compatibility policy
   cannot already use the review. If facts/revision changed or source scope
   differs, hold. If unchanged under current stock compatibility, no new
   target is proposed.
5. New review bytes must be separately admitted (new owner authorization
   and independent acceptance pins for the exact new plan). The planner
   produces neither approval nor receipt. A pure validator rechecks the plan
   and new admission and requires unchanged source, mapping, fact,
   coverage state, condition summary and original reviewed-at time.
   It does not write or grant authority to write.
6. A separately authorized, currently scoped existing
   `apply_coverage_review` path handles any eventual new receipt with its
   normal immutable stream CAS, resolver, pre-write authorization, commit
   and readback. An inactive definition, prior authorization marker, or
   successful diagnostic does not authorize registration.

No new production route, grant, source attachment request, registry
write, coverage write or analysis verification promotion is provided here.
Canonical actor and callback composition remain separate deployment work.

## Actual Positive19 historical comparison

- Old registry/analysis 1/169 and fresh 2/170 (owner separately recorded
  submission); 274 field addresses in each actual typed readback.
- Historical pinned plan SHA-256
  `3afb6a8a92c524240fd51c4e0f1a3c1dd91dcbe5a73449e2e52659c7df29adac`;
  old committed registration receipt SHA-256
  `f60ab3b8eb349580faca6e7a9bffd58766e127b9e628549a290c4369b0f2aac8`.
- Verified all 19 exact historical admission receipt bytes against the
  pinned prior plan and authorization marker. Old canonical registration
  aggregate lists 19 receipt pins and had an independent read-only
  registration check. The offline exercise does not impersonate that
  actor or assert a fresh authorization.
- All 19 source-reference sets requalified against 544 exact held source
  lines. Complete 19 old/current field preimages and receipt pins retained
  privately, result SHA-256
  `0d088ce5d51874fea0063058fb5365b2d3dde41e9d16402b8251ca9c4329c0bf`.
  Exact actual replay before and after guard changes was byte-identical.
- 18 unchanged, require authorized requalification. Three old positive
  mapped facts: `procedure.etp_name`, `qual.experience_contract_count`,
  `qual.experience_min_amount`.
- 15 unchanged unknown scalars with qualified positive conditions:
  `delivery.address`, `delivery.city`, `delivery.region`,
  `delivery.onsite_visits`, `scope.period_start`,
  `backup.frequency_hours`, `backup.retention_type`,
  `licenses.required`, `sla.channel_email`, `sla.channel_phone`,
  `sla.service_hours`, `sla.urgent_resolution_minutes`,
  `sla.resolution_time_basis`, `sla.reporting_trigger`,
  `economics.billing_trigger`. These stay UNKNOWN, not searched-not-found,
  until a different independently justified semantic assessment is admitted.
- One changed: `sla.coverage_24x7`, previous unknown scalar at field
  revision 0; current KNOWN true (INFERRED/UNVERIFIED) at field revision
  170. Old conditional receipt is historical only, excluded from any
  unchanged requalification. A new substantive positive mapping review
  would be needed, with no inference of personnel availability.

No new review receipt, approval, coverage revision or live mutation was
created. Independent source review of this candidate and sanctioned current
owner/custody composition are prerequisites for further admission. Tests
(155 PASS + 8 subtests on Python 3.15.3) include isolated canonical stream
verification, source and actor revocation, changed preimages, unchanged
same-registry compatibility, missing lot proof, NMC/title/customer/source
scope changes, prior authorization reuse, and changed semantic content.

## Explicit readback provenance guard (R2)

The trusted server planner now additionally requires a
`verify_readback_preimages` callback. It receives immutable exact old/current
tender, snapshot projection and target-field digests plus ordered projection
addresses and both typed targets under the canonical authenticated principal.
The callback must independently match historical retained authenticated bytes
and perform a fresh canonical current read. Syntax-only comparison or caller
flags are not sufficient. The planner verifies this both before and after
source/historical checks and rejects changed input bytes, targets or record.
The successful server planner records the verified readback commitment;
offline comparison cannot claim that verification.

The exact per-field proposed plan commitment formula is unchanged. The
previously sealed **inactive** 18-field plan (SHA-256
`a889206f57b52c25666c54517b781d7ae72906602531d14147654fc80c0219ff`)
remains byte-for-byte intact; it binds the 18 old/new field hashes and old
and current projection commitments, 19 historical receipt hashes/stream
guard, and invalid new templates. It does not authorize deployment of the
R2 source. Independent R2 source acceptance and current canonical readback
verification are separate prerequisites before any new owner admission.

R2 related test suite: 157 PASS plus eight subtests, including missing,
negative/revoked, altered snapshot and input-mutating callback cases.
