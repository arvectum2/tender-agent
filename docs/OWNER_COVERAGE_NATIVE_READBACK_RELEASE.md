# Bounded inactive coverage readback release plan

This release is only for observing the canonical current owner coverage
stream using the existing authenticated native route. It is **not** the
Positive18 mutation release. Current TA service reports source
`41d24ddf0be6b1636243b013193eb7e5ed05d270`, tree
`88b3520e39ade70a3f7e64206d34ec5d0bd178bd`, schema
`133_owner_coverage_stream`, analysis catalog
`f170c8005753ee845edc63ae3f0d5212eedcec42be4077d55834f83ef00432a0`,
legacy tool catalog `ac9b9665d881d8de0e0f743e1a938af0f2ca6e5cb9924499896fda329b86869d`,
append catalog `fef9db9bd88bb886ea53eb2a4cec96806352a98881b6d753306937da5877afa1`,
active append policy `93309df8b288133270e278ce8bd56941a41796f2c5771f2a47f59d5b6dff4962`.
No live state is changed by this source plan.

The TA candidate applies only four runtime modules from independently
accepted `c4474ba`+`79be9ae` and their two tests/docs against the exact live
source base. Patch SHA `a5b0a335dab4e67ff9fe797fe857f773a0d276e8c437e246a2bcbc65668162b2`.
The first isolated CP3.15.3 run passed 55 tests and had one legacy socket
`BrokenPipeError` in `test_denials_before_database`; one bounded exact repeat
passed 56/56. Three isolated original-base runs of that single test also
passed. No reproducible baseline or new code fault is asserted. Additive
gateway source candidate `2ecaa91e7f745823e038b224178065484fabbf15`, tree
`caabdc6ed8218415a326983981c6e26151452b1b`, is against exact locally held
main `1ed7a0aac84df50ee528516d3786d450d829aa36`. All three gateway module
preimages equal actual live source; nine other live modules differ, so
whole-repository replacement is forbidden. Isolated copy preserving observed
live divergences passed 16/16 Node26.15.1 after adding required resource
policy and Linux protocol dependencies to the isolated test fixture.

## Why neither an existing endpoint nor the old deployment grant suffices

Existing ordinary TA `tender_get`/`analysis_get` do not expose the complete
current coverage tail/count/actor equality, and the historical Positive19
proof is tied to the old card revisions. The native normal dispatcher,
signed client and gateway originally permit only 13 exact operations. The
new operation is preserved as a separate schema4, server-pinned one-card
read extension using the same authenticated subject/scope `arc:read`, same
signed native IPC and no new credential, OAuth capability or grant. The
legacy base catalog pin must remain unchanged (append policy binds it).
The single definition SHA is `5168806003d77b6288c8785d86b529ba293a2a9bf61e4a6d7e2b3e4b9bed1461`;
combined TA catalog14 SHA `a05954342c2ef14b28da7fb9d33fb3e0621423c440ebdd6d2390f4d34f568fab`
is a separate readiness assertion, not the append authority base.

The current TA launcher is bound to an earlier combined schema133 owner
authorization and immutable source/manifest. That earlier authorization is
not transferable. A new inactive launcher/readiness candidate must be
prepared with the specific new source manifest, current DB-binding checks
and normal legacy write/append behavior preserved. It should authorize
only deploying the one additional read, separate from registry lifecycle,
analysis update, coverage mutation, migrations, AWM or new provider calls.
Do not invoke the old deployment coordinator, replay old positive-review
receipts, rerun DDL, or mint a new grant. The exact old source, runtime,
launch/root pins remain intact for recovery. A new launcher/package is a
required future deliverable before any production approval.

## Build and independent acceptance before owner release decision

1. Reconfirm live baseline process, readiness generation and exact source,
   launcher, configuration pointer, gateway source roster, socket ownership,
   canonical schema/catalog and append policy. Any drift or newer release
   requires a new exact rebase/manifest; do not roll back fresh work.
2. Seal the exact four-file TA source delta on that actual release, Python
   3.15.3 and existing dependency lock; verify every changed old/new byte
   and full release manifest. Seal the new launcher/readiness with exact
   source tree, TA normal+append flags, legacy/base catalog hash, separate
   native extension hash, no migration/startup DB write; schema/role/readback
   checks reuse the trusted canonical DB session and role, not a new DB or
   user. No direct credentials or plaintext in artefacts/context.
3. Stage only three edited gateway modules, two generated JSON contract
   files and a new mode schema4 wiring config derived by trusted existing
   server-side configuration custody. Keep normal13 + append3 definitions,
   append authority and its base pin byte-identical. Schema4 exact owner
   card/expectation is pin-bound; fallback and default still deny extension.
   Keep all unrelated native gateway files, OAuth, dependencies and processes
   unmodified; use exact live-overlay test, not a whole-main deployment.
4. Seal immutable package and independent acceptance with rollback preimages
   and hashes. Before activation, save recoverable exact owner-only copies of
   old launcher/config/manifest/gateway files and pin current active service
   identities. Existing private key/nonce/approval/audit/history state stays
   in place and is never copied into source or replaced. Validate that the
   prior launcher can be restored without replaying old activation/DDL.
   Test synthetic signed native IPC, no new permission, no write grant,
   exact read-only PG transaction boundary, default/fallback deny, wrong
   scope/revisions, readback mismatch, malformed responses and old write
   approval/append regression tests. No production test writes.
5. Only after exact independent acceptance and a separate owner release
   decision for this package, schedule bounded cutover. Preserve production
   backend, daily DTR, AMC V4 and historical data; restart only the narrow
   native TA owner-chat listener and existing gateway if required by existing
   registered tool advertisement. No OAuth reconnection or new scope.
   Gate activation on fresh readiness and matching gateway base/append pins;
   if validation or expected scope/catalog fails, stop and restore the exact
   native preimage under the admitted rollback, retaining logs. No retry of
   ambiguous mutations (this stage has none). No deletion of historical data.
6. Confirm legacy read and catalog behavior, original protected writes still
   require approval (non-mutating simulated/inspection only), append policy
   remains unchanged, V4 and current registry/analysis readbacks preserved.
   Call the exact externally authenticated new read once using `arc:read`;
   confirm explicit READBACK_PASS, nonarchived, same current catalogue, exact
   expected registry/analysis/coverage/count/ordered hash and all receipts
   actor equality; preserve fresh signed/native and ordinary-chat readback
   evidence. Mismatch or missing operation is HOLD; never infer stream19.
   No source-provider access, new registry record, secret retrieval, approval
   grant or AWM handoff. This closes only the current coverage observation.

## Positive18 remains separate

Even an exact fresh stream19 proof cannot authorize applying Positive18.
The sealed inactive plan keeps 18 unchanged reviewed fields, excludes the
changed uptime, and retains historical19. Rebind current fact/source/readback
preimages and current exact owner/source/independent acceptance at the
separate approved transaction boundary; the source-only staging batch
`98c310fa` calls the canonical `apply_coverage_review` inside one savepoint
and caller-owned outer transaction. New authorization and source receipts
must be generated only under the actual established sanctioned approval,
then independent fresh post-commit exact readback and separately admitted
AMC current coverage projection validate stream revision/count and new rows.
No automatic fact/lifecycle update and no blanket VERIFIED or absence claim.

## Confirmed AMC compatibility HOLD (before any activation)

The currently admitted schema133 AMC launcher verifies an exact TA readiness
schema3 field set, pinned source/tree/manifest, old deployment package,
normal generation9 (fallback generation9/10), source tool count13, actual
PID and socket. It also verifies exact current ARC readiness, linkage to
that TA readiness, gateway launcher/plist/runtime files and actual PID/socket.
The V4 R1 launcher invokes this original admitted startup path. A new TA
source/extension and readiness generation would therefore invalidate the
old read-side admission at startup. Merely leaving the existing AMC process
running is not an operational rollback or restart proof. A5 independently
confirmed this source dependency; no launcher or deployment was changed.

The release cannot be activated as TA/ARC-only under the requirement that
AMC V4 and previous runtime remain restartable. A future admitted package
must contain a narrowly changed AMC readiness compatibility/preflight
contract that records the old historical activation and Positive19 separately
from fresh current TA/ARC readiness, checks all new exact pins, owner scope
and live PID/socket bindings, and preserves existing V4 UI and all canonical
registry/analysis/coverage readers. The old startup pin is never waived or
rewritten in place. Establish bounded inactive candidate/rollback of all
three native registrations and prove restart/rebind with original retained
source, launcher/config and independent acceptance; no schema migration,
new write, new review grant, provider call or V4 semantic change. Until this
is feasible, do not generate a substitute readiness claim or a production
activation package. Current owner approval would not cure missing
technical restart compatibility; no approval is requested at this stage.
