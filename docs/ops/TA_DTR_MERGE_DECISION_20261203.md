# DTR exact-head merge decision packet — 2026-12-03

Independent code acceptance: GO. Merge and rollout are separate gates.
No new approval, merge, activation, recovery or historical authority granted.

## Accepted inputs and evidence

- PR769 head 784b77fcb0f76854d6e27a91ca4211639571da73,
  base main 72a249d0030a192f3f1b04b41e5d83fba3c4e3ab;
  head tree 24fa2b15f2d12ad60e1525f453df4aca3e431eca.
- PR770 head b7efde3b20560a0c63023d97dbd426fa06d3119f,
  base exact PR769; combined tree 341809c75aa2193f17605ca5776287fe4d8e7d2a.
- Third review retrieved from the existing independent ChatGPT review chat
  on Mac mini: F01-R1/F02/F03-R1 GO/CLOSED, PR769/770 and combined code GO.
  Reviewer independently verified caller no-replay and bounded read cases
  (growth, truncate, replacement, symlink, FIFO, same-size mutation).
  F03-COMPAT protocol GO, implementation/execution HOLD; old v1/v2 fail
  closed. No new code findings in reviewed scope. Merge readiness HOLD
  until quality CI and separate merge decision; production NO-GO.
- 282 author-side focused tests passed, 61 existing warning instances.
  These are not independent evidence. Full hosted CI still awaiting
  quality at last observation, other jobs including PostgreSQL passed.
  PR769 run 47128422717, PR770 runs 47128424007 and 47128424680.
- Verified main ancestor of PR769, PR769 and active 8e741462 ancestors of
  combined head. Eight paths in PR770 vs accepted PR769. Diff check PASS.

## Exact merge sequence, conditional on explicit admission

No matching queue auto_merge admission found for these specific tasks.
Obtain a separate exact owner decision, or verified applicable queue and
company AM-4 gate; do not infer automatic authority from code GO.

1. Recheck remote main, both exact PR heads/bases, full required CI,
   rulesets, reviews and clean merge state. Stop on any discrepancy.
2. Merge PR769 via ordinary merge commit preserving accepted head ancestry;
   never use admin bypass, force push, branch deletion or squash/rebase.
   Verify remote main contains accepted PR769 and exact PR769 tree.
3. Retarget existing PR770 to main, preserving PR769 branch and ancestry.
   Verify the new base tree is identical to PR769 reviewed tree and the
   new merge preview equals exact reviewed combined tree 341809c7.
   Require fresh applicable CI and any required review after retarget.
4. Merge PR770 by ordinary merge commit preserving both accepted head and
   active 8e741462 ancestry. Verify resulting main tree equals 341809c7.
   Stop rather than incorporate unreviewed differences. Record exact
   remote merge commits, CI, independent and owner evidence in checkpoint.

## Separate production decision (not authorized)

Active TA 8e741462 source and venv present; TA/DP health HTTP200.
Governor fresh normal/10, free memory72%, pressure1, thermal0, disk139.78
GiB at 14:44:18 UTC. Meets observed numeric replacement-only thresholds,
not proof of idle requests, locks, backup/restore or activation admission.
Candidate has no checked dependency/migration/runtime launcher changes.
Use existing 25-Nov resource policy and coordinated release runbook:
pin actual accepted main release, build/stage and verify source and venv,
exact rollback artifact, current backup/PITR, WSF07B separate exact rebind,
no active affected work, resource and maintenance coordination locks.
No DP replacement merely because TA changed; no additional model launch
or DTR replay. Verify actual contract/auth/runtime parity, not HTTP200 alone.
If failed, use existing bounded rollback procedure, not an untested repair.
Actual rollback has not been exercised here. Historical recovery remains
HOLD, PR765 GEH and TA/DP archive bridge are separate. Real EIS source
compatibility remains unverified. Code GO cannot authorize these operations.
