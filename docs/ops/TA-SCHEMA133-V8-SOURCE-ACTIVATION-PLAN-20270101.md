# Schema133 /3 source-only activation — plan, not deployment authority

**Actual inactive stage GO; activation HOLD.** This plan updates the existing
source-only sequence for the verified R6 source and the currently deployed
AMC V8. It is not an executable installer or a native approval. Do not replay
the old migration coordinator, historical V7 activation, or the now-completed
inert materialization. No feature/permission/DB/provider operation was performed.

## Exact inputs and partial rollback evidence

- TA PR833 merge `9fa5b4bdd60a36adc7b9a7f98ccba65b9de36992`, source
  `ab378d5a3e5a6814553355ec373f3426a559a91d`, tree
  `50cdfc22d360a79f4e9ee370162ceffac50c0d36`; exact 10/10 applicable CI and
  GH/GV/local tracking. Completed inactive stage receipt
  `7f72f0d6d0519f1029da8bff408472a45093b4aabc3cbac93e96e3ed2f66e763`,
  source manifest `348946deae0ea6d831eec070c0ed89168400fe57f2bf17a6b2e00b0f66833e94`
  (5,118 files), venv manifest
  `086b4304981a7bf497fdfc9001e915d43a98405c8bfd9aecad2c4cc0a2c45c05`
  (2,822 entries, CP315.3, SDK0.5, 44 distributions). Temp cache absent.
  Independent actual inactive stage GO, distinct from activation qualification.
- Active TA old source `41d24ddf0be6b1636243b013193eb7e5ed05d270` /
  tree `88b3520e39ade70a3f7e64206d34ec5d0bd178bd`, application manifest
  `2463e0726ca97d30e05245f8a059214a177eb0ae11559fb793c3a9647484e268`;
  backend marker `9a0d7a55192d6a4f30911b6a33ae874029363726fe8f37819d1086d62a8f673f`
  and prior readiness `ff5fc1b5b58d05318f6c93531e8023d87b8a0bc02eb6b5421d1aeb4c902d0acf`
  verify historical generation 9. Backend and owner IPC process identity
  alive (8933, 9042). Previous backend/daily wrapper bytes preserved in
  earlier plan and match active copies:
  `b837861fa73ddfe7d367db4577c9608e00c276f0b35eb9b3c47f0caa3173f2f8` /
  `2a4a16916eeccb958bc478c5383c713711d8c2b6cd1b38dc3138149f5f0dcd96`.
  Active owner IPC and daily plist hashes also matched their earlier pins.
  Existing schema133/historical DB binding and activation receipts are not
  modified; actual pre/post role probes remain unperformed here.
- ARC prior ready pointer
  `87b3ca9a6f9eaca621177e55f4383078f67dc4bc82d5d311fc9e92aab7a5d515`
  exact, old gateway PID 50285 alive. Existing gateway/runtime/tool-policy
  and socket admission must stay fixed; exact fresh gateway file preimages
  still require the proper authenticated rollback package.
- AMC V8 exact currently installed plist
  `0cae4d05fdb16c3391ebe244759789f8d3238656cba7fc8176cacc88566bcafb`,
  launcher `e14c568e52fe07c93e13f6c98ad83a57b3a6e25bc002628307378d26f94a047e`,
  metadata plist `5aa908fe7dbb10061b1ca438c3bd7dce1c54a8e4a97b376ba348c61de5017303`;
  owner portal running PID 71406. This is identity readback, not fresh
  authenticated GET smoke or a full recoverable V8 preimage receipt.
- Earlier plan digest `6eaea71c5f3c2f73872026338584d595e912ab42c2148682b624692a9aee5606`
  and rollback instructions `a24f0d21959b0554bc5dbc5c9335bab35a806d0c5e7f2e69bcc8ef5fa287435e`
  are retained as design predecessors only. Their candidate release and
  V7 assumptions are stale. Existing /3 source contract
  `source_release_binding_v8.py` is a pure validator; source search found
  no runtime call to its verifier outside its shared semantic implementation.
  Source GO does not mean coordinator, fresh proofs or rollback launcher exist.

## Next executable step — exact staged qualification only

[`source_release_binding.py`](../../src/modules/owner_manual_register/source_release_binding.py)
`_reviewed_materialization` /2 requires reviewed exact staged manifests
and equal normal/optimized qualification count >=17; the stage receipt itself
explicitly does not claim such test qualification. Use the staged immutable
source + staged CP315.3 venv for **only** the existing 10 + 9 standard-library
unittest cases, `test_owner_source_release_binding.py` and
`test_owner_source_release_binding_v8.py`, each normal and `-O` with no
bytecode writes, isolated clean environment and deny network/live writes.
They are synthetic contract tests; do not perform full CI or materialize
again, use a new installation or touch real DB/provider data. Record actual
19/19 each only if observed, emit canonical qualification and separately
independently reviewed-materialization /2 evidence linked to exact manifests
and prior one-shot package. The existing /2 schema and `verify_successor_v8`
must be used without inventing favorable counts or translating the inactive
stage receipt into a deployment authorization. If required by native action
rules, obtain a precise approval for this bounded qualification only (no
service restart or feature enable). This is the next useful available action.

## Native activation prerequisites and coordinated effect (later exact choice)

1. Reuse existing read-only role-bound qualification mechanism with separately
   admitted exact scope; no direct SQL mutation, migration or positive19
   replay. Obtain fresh pre-role evidence for the old schema133, restricted
   role, existing binding/catalog/ACL and actual counts. Fresh V8 GET smoke
   and actual independently verified recoverable preimage manifest + exact
   restoration plan must match existing /3 shape; the partial identity
   observations above do not suffice. The /3 freshness window is <=15 min:
   capture live preimages and actual approval in proper order. Produce no
   fictitious role, GET or recoverability assertion. Retain the observed old
   release and preserved wrapper preimage bytes until independent acceptance.
2. Prepare narrowly scoped source-only producer/consumer/coordinator and
   rollback implementation using the existing /2+/3 validator and old
   source-only plan, not the migration coordinator. Its package must bind
   the exact new source, materialization/qualification, prior TA/ARC/AMC
   pins, pre-role proof and actual V8 successor launcher/plist (the same V8
   source is allowed; never restore V7 as successor). Independently verify
   fail-closed mismatch, uncertainty, source lineage, and fresh rollback
   readiness; do not change scope or permission policy. No executable
   implementation was admitted by today's plan.
3. Only then ask the owner to approve one exact coordinated **source release
   rebind**: switch only the backend and daily wrapper release references to
   the materialized candidate (schedule unchanged, exclusion/no daily job
   running); verified stop/start of exact owned TA backend and owner IPC,
   new truthful readiness generation (currently gen9 -> gen10 only if
   unchanged); ARC receipt-only rebind to exact new TA readiness, preserve
   existing gateway runtime/policy/catalog/no new grants; restart same AMC
   V8 owner portal once only if exact new distinct PID/readback required;
   leave metadata refresh unchanged. Recheck exact current preimages before
   effects. New source readiness, post-role identical old/new scope/counts,
   ARC matching readback, protected actual owner GET + direct rejection and
   dated-filter V8 behavior must all pass. No real provider call, DB
   write/migration, data-source grant or feature change as part of this step.
4. On failure/uncertainty use exact owned-process stop evidence; restore old
   release `41d24ddf…` and verified old wrapper/plist/V8 bytes, not old
   database contents or stale TA/ARC readiness pointers. Use separately
   reviewed rollback launcher that accepts exact failed predecessor and
   generates fresh, truthful matching readiness; verify old schema/role,
   source and AMC V8 actual protected read-side before declaring recovery.
   If ownership, role or rollback proof drifts, HOLD and preserve audit;
   no blind restart, no unproven write mode, no manual retry.

## Tenant/catalog is a subsequent separate authorization boundary

The staged source already installs the existing SaaS router via
`src/main.py` and router registry; settings default
`saas_foundation_enabled=False` and `_principal` checks this existing
gated internal pilot before existing tenant Bearer authorization.
`/api/saas/me` may deliberately 404 if disabled; the historical native
404 is not proof of the actual live flag or absent route. The source-only
rebind above must preserve feature settings, including separate discovery,
schedule and commercial capture gates. Enabling the generic SaaS feature
is not a read-only catalog grant and may expose broader pilot routes:
do not change it here. A future exact internal-only activation of its
existing authorization path, if needed, requires separate scope review.

After native source readiness, establish the actual owner's current
authorized existing TA tenant/member/customer, legal/role context and
server-controlled canonical source/UUID grant. The owner uses the existing
authorized sign-in/session only if required; no pasted secrets in chat,
old unrelated Pilot token, fabricated owner mapping, registry ACL fallback
or new credentials/grants. The existing inactive `catalog_channel.py`
factory and admitted-catalog service must be composed only with verified
owner/scope resolvers and authorized internal transport, not a default
public endpoint. Then perform one real authorized canonical read and
readback/foreign-scope rejection in AMC, retaining finite dated coverage
and unknown values; no separate catalog/database and no market-wide claim.

All Spec004 F0–F6 and AMC-003 formal gates remain OPEN. DP isolated PG19
qualification/WAL hold also remains distinct. This plan changes no live
service, feature, database, permission, schedule or provider.

## Prepared exact offline qualification package — no execution

The next bounded qualification has an inert private package, not a
coordinator or new deployment. Exact launcher SHA256
`ec836a3b6b8c13596643987c52a0db887197c939c14b2a7a8ed07414d48d0ea9`
(1,187 B), qualification source SHA256
`fb7e77f600307e7bd0d6bc6f7eef2bee0ec963b6f78c44a6ca7cce1020c75b87`
(7,392 B). Static AST/compile (including embedded stdlib test runner)
and shell syntax PASS; exclusive result directory absent. Exact
read-only staged interpreter and two test/two module hash pins match
the actual materialized manifest. No qualification execution yet.

Once independently reviewed and given its own exact native approval,
execute only existing 19-case binding suite normal and optimized using
the actual immutable staged venv; require exact interpreter prefix and
CP315.3, expected test count, no skips or unexpected outcomes, 60s limit
per run and 180,000ms maximum native allowance. Sandbox denies network
and writes outside the exclusive new result root. Readback pins the
stage and existing TA/AMC identity before and after each run. Outputs
only bounded synthetic logs, actual canonical qualification and
associated factual receipt; no stage rebuild, live service call or
independent materialization/activation verdict generated by the runner.
The prior actual stage and its manifests remain untouched.

After actual successful qualifier evidence and independent reviewed
materialization /2, the existing pure validator supports assembling
the exact materialization evidence envelope. It does not itself admit
a source release, create a role/preimage proof or run a coordinator.
No new generic activation command has been prepared. Producer/rollback
implementation would be a separate narrow source task only after the
actual inputs and authorized scope are established.

## Actual bounded offline qualification result — 2027-01-01 16:55 MSK

The separately owner-approved exact qualification completed once: native
job ID `c5aba25f-fad2-4531-a093-9b7f9ae2e667`, exit 0 at 16:55:04 MSK.
Readback of the result confirmed exact source `ab378d5a3e5a6814553355ec373f3426a559a91d`,
tree `50cdfc22d360a79f4e9ee370162ceffac50c0d36`.
The staged CP315.3 interpreter passed all 19 binding cases in normal mode
and all 19 in optimized mode. Both exact stdout pass markers, exit codes
and recorded log digests matched. Canonical `QUALIFICATION.json` SHA256
`1cf50e10ffd976a407442fa15b4ff0667f1c8d690c1ebfcd30f395e8ba7ea38a`;
`QUALIFICATION-FACTS.json` SHA256
`723a58a28c6dbb41ae6be55470569c4442deccddfd772311c117f4e432ef4565`.
Facts state `INACTIVE_QUALIFICATION_FACTS_ONLY_REVIEW_REQUIRED`;
qualification state `READY_INACTIVE_SOURCE_COMPOSITION_NOT_AUTHORIZED`.
The existing stage receipt, source and venv manifests, and four prior
TA/AMC active identity pins matched before and after. No runtime or stage
change, DB write, provider call or new admission was observed. The earlier
qualification preparation entry remains historical, not a second run.

The next minimal transition is to obtain independent reviewed-materialization
/2 against this actual immutable qualification, then prepare the exact
existing source-only release binding with fresh authenticated owner GET,
role and rollback preimage evidence. Actual activation remains a separate
owner-authorized native operation; no feature settings, grants, live DB/
provider operations or authority changes are implied by qualification.
The existing authorized tenant and canonical read path must subsequently be
verified before AMC may present live catalog rows. No repeat qualification
is required for this exact unchanged candidate. DP runtime and full market
coverage remain unproven; all existing formal gate states are preserved.
