# Schema133 source-only successor /3: preserve AMC V8

Source-only candidate; no live switch, new grant, migration, source intake,
database write or provider call. The existing /1 and /2 V7 contracts continue
unchanged through the public source_release_binding entry points. The /3 entry
points live in source_release_binding_v8 and require /2 reviewed materialization
(previous source and venv manifests, qualification and independent review).
The shared semantic gate always reconstructs the validated draft; it does not
accept an arbitrary draft from the caller.

## Observed historical V8 predecessor (read-only ARC checks)

- Original V8 source: 6254d5d20b0bb6cc5cb143d42301ab750afe74ad, tree fb1e63f14cd46b1f9624a720a9e9309e4e04b8d2.
- Manifest 61de309f160e89da07bcc2968d1196344bd2be0a3a297baebda83bc4dd13407c;
  independent GO 69d39cf845f58387be9f49df37843bcd177a86dd2346db095cb17d237ec12128;
  historical owner V8 authorization fc3bf22a6cedcda70a00891acf9d5d9e3d65dc668130bd6ab22e30b62038760b.
- Historical SWITCHED receipt 50488e0353a84a9ac48810d65e39bd9679fea55778e345eeabbf89264dabed13, distinct old/new process identities; previously installed V7 plist a1f6fb65cc62085cab745e627a08b5eaa5cf6b7921136a9ebc98b4529f62aeb7.
- Actual current V8 plist 0cae4d05fdb16c3391ebe244759789f8d3238656cba7fc8176cacc88566bcafb and V8 launcher e14c568e52fe07c93e13f6c98ad83a57b3a6e25bc002628307378d26f94a047e were independently pinned by read-only file inspection. Activation records metadata plist 5aa908fe7dbb10061b1ca438c3bd7dce1c54a8e4a97b376ba348c61de5017303 unchanged.
- Historically observed dated archive table: 3 rows, exactly one known filtered match; owner root/registry/analysis/approvals GET200, batch GET400, direct and direct-filter 403, invalid filter400, 23 anchors, AWM and Sioniki visible. Neither archival readback nor V8 permits full-market claims.

Old V8 authorization and activation files are not canonical JSON; do not
rewrite them under the historical hash. The /3 contract accepts byte-pinned
historical shapes with strict keys and scope from original artifacts. New
receipts must be canonical. V7 history stays byte-pinned; V8 history cannot
replace a V7 receipt or serve as authorization for a new release.

## New evidence and admission boundary

1. New V8-specific draft /3 uses the unchanged reviewed-materialization /2
   contract, plus exact V8 manifest, original owner authorization and IA,
   linked activation receipt, canonical fresh V8 live preimage and canonical
   independently verified recoverable rollback preimages.
2. Live preimage binds current V8 plist, launcher, metadata plist, actual
   PID and GET-only dated-filter readback. The rollback envelope binds both
   existing TA/ARC readiness, their exact source and gateway pins, that
   live preimage, separately authenticated actual preimage manifest and recovery
   plan; it asserts no database replacement. The live/rollback receipts
   must be fresh within the existing 15-minute window and precede new approval.
3. New exact package /2, authorization /2 and binding /2 use the explicit
   SOURCE_ONLY_NO_DB_WRITE_PRESERVE_AMC_V8 scope. Historical V7/V8 approval
   message IDs (and reply targets) cannot be reused. They are represented by
   their digests in the new draft. Existing historical DB binding and
   activation, current gen9 and new gen10 TA /4, pre/post restricted role/
   schema/tables/counts and fixed ARC /4 gateway/policy/socket identities,
   two new disjoint TA socket identities, fresh receipt ordering and material
   pin checks all remain common and unchanged.
4. New amc.v8.schema133-source-only-readiness/1 must preserve exact V8 and
   V7 history, rollback/metadata pins, actual new PID and operator readbacks:
   known dated-filter match, valid anchor/scope, invalid filter 400, direct
   access 403 and owner GET200, no test mutation and no DB/provider writes.
   Dated archive row total may grow naturally; it never proves the current
   market is complete or current official status verified.

This only matches independently authenticated evidence. New actual V8
preimage and rollback-proof producers, independent materialization review,
actual role probes, separate exact owner authorization and coordinated
installer/readback are NOT supplied or admitted by this candidate. The
existing native materialization remains pending its own local approval.
No historical V7 or V8 receipts were replaced, no production readiness
receipt generated, and no authority inferred from source contract tests.

### Independent F01 correction

An exact historical V7 plist or launcher is a rollback preimage only: either
pin alone is now rejected as a /3 source-activation target, even if the whole
package/owner/binding/TA/ARC/AMC chain is rehashed and claims V8. The historical
V8 manifest itself may not alias the known V7 launcher. Exact current V8
plist/launcher continuity is still allowed with independently authenticated
current preimage, new explicit package and approval, distinct post-rebind
process identity and all V8 readback/role/ARC guards. This is not permission
to activate or rollback. Legacy /1 and /2 public contracts are unchanged.
