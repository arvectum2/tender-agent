# Repository reconciliation — 03.12.2026

Baseline 3b2a9fbcb8e084cea0145e4bac8371376957691a; post-merge CI 47158560752 success.
Owner requested remove duplicate work, integrate verified needed changes, and update
roadmap/spec. No production mutation or blanket permission to merge unaccepted code.
Prior audit: 29 redundant PRs retired, 18 admitted cache-only worktrees removed;
branches/history preserved. No repeat cleanup.

## Exact open PR inventory

Counts from GitHub PR file lists compared with main blobs; mismatch is NOT proof
of unique functionality. Stale stacked base, superseding implementation and
historical evidence must be distinguished. No broad merge of old root checkpoints.

| PR | Audited head | Files / exact-main | Disposition and single scope owner |
|---|---|---:|---|
| 765 | d734fc0f5410bcc96f110fe978b4709de3395015 | 19 / 0 | Retain GEH review/recurrence and common lease delta; exact CI green, independent GEH acceptance and latest main integration outstanding. Reconcile exact OCR host eec71aa3, not duplicate worker |
| 761 | 6c8b93570182a1024ed1a16b9a5b0131cbaaa9f8 | 3 / 0 | Historical only; retire after recording successor. PR759/760 merged, old staged 90170bb3 CI9/9 and 36 tests, source/venv staged, inert backend pending then-required rebind. Current active 8e741462 and SPEC006 final timeout supersede old resume. No old grant reuse |
| 728 | 96d0921df2dc7e5e3170dbe81a62d0a8304a6524 | 2 / 0 | Historical only; retire, preserve exact old source PR726 c75a9356, pinned 6ab4ae08 CI9/9 mirror, staged receipt e997635f... and separate PG18 host:5432 vs Docker PG17:55432 / PG16 test. PG18 not admitted by old maintenance. 25-Nov controlled reboot/TA+DP activation already documented, no replay |
| 727 | d80033f1fe6786f0a837d62fd816ff7fa3120717 | 2 / 0 | Superseded old waiting-window checkpoint; same PR726/6ab4ae08 CI9/9, isolated dual-DB restore evidence remains historical, no new maintenance grant. Retire |
| 660 | e42cbf8e36d326de7bdde55ce8524e7ae63ef0a5 | 9 / 0 | Main has private bundle via #674/ac0a8cc8/2fbc562f, different API and review contract. Retain until scoped comparison of exact digest/scope/selection and missing behavior; do not overwrite newer code |
| 639 | 9f3af30187d28fcc5091aef395b8140aea469bd2 | 11 / 0 | Stacked GPB technical ZIP review, keep unique safe archive changes; reconcile with #528 only after correct base, extraction and source gates |
| 599 | 2e7ec636b12d7ac09ce865a17c2c483146f2fda6 | 11 / 0 | Superseded publication registry architecture: #603 b843f92c completed, main a664b0a4/7cb0dddd versioned publication/withdrawal events, case-scoped read-only endpoint, pinned clients, default-off. Old prototype is not the current release format. Retire without old code merge; retain old ref |
| 528 | 6fd845998d672e0deb290da63b9a756459a2e010 | 62 / 0 | GPB discovery + GEH/ZMO historical shared changes; compare four divergent parser/import paths and #639 technical ZIP residual, one source owner |
| 527 | 85d2495198a876f4e0433175ddd3b8c28d85cb5d | 62 / 1 | SIBUR/B2B/UPS/storage mixed; DIRTY and failed CI. SPEC007 documentary closed at c21b8694, not whole-branch acceptance. Reconcile #686 and remaining queue; no mass import |
| 521 | 124c70f69d06185bea9ee121af0908df09bb8f3f | 790 / 0 | Large PQ/market-intelligence accumulation, two CI failures; decompose by original Spec001 criteria/evidence and overlapping B2B work. No whole branch merge |
| 500 | b9cf7ce716ce65c7d2cac71e49f3afe0ed692724 | 16 / 0 | Historical Gemma numeric/citation/official-source guards, distinct from wake stability #769. Narrow port after exact current benchmark/guard comparison, no old runtime overwrite |
| 483 | 3602e48d301dc2a7d9e93a6416e5a89fd60c6bc0 | 8 / 0 | Historical B2B snapshot, 2 code paths. Preserve source dates; merge unique reusable script only in #477/012 owner scope |
| 479 | 693622cdd32fde98b65db769fd3adb55c502dbf9 | 1 / 0 | Superseded root checkpoint only. Oct18 PR477/478/479 57/57 historical CI, 128 PRICE01 focused tests; #478 and #603 now merged. Retire, B2B still open |
| docs/ta-stage-batch-20261201 | 99c94fe7131542bb266d3639ed9de3b95b1383f5 | 101 branch commits | Found already existing pushed branch without PR. Retain exact SPEC006/007/008 evidence and current root pointers, merge current main without code changes. Exclude two candidate skill promotions. Publish one docs PR, not a new competing spec branch |

Historical #599 and #660 both compared against actual main source, tests and
merged history; #599's old registry schema deliberately superseded, #660's
scope and expected digest API differ and must not be silently declared
equivalent. Counts are inventory, not proof of semantic completeness.

## No-open-PR current owners and branch hygiene

Remote-head snapshot: 698 refs, 696 distinct tips, 391 exact ancestors of main,
307 not exact ancestors or unavailable ancestry. Preserve refs; no remote
branch deletion. Existing two Git stores previously had 347 registered
worktrees after approved cleanup; this run rechecked 252 in the accessed
full store, not a new exhaustive cleanup. No worktree deletion.

Recent relevant remaining heads: fix/sibur-lineage-queue-20261201
c21b869432f1925813e81177c1601808a3ae7d5b (SPEC007 independent documentary
GO, actual worker runtime HOLD); fix/geh-ocr-host-reconcile-20261201
eec71aa398bc (review-only host candidate). Local consolidated DTR/DP archive
bridge is not an open PR; keep existing owner checkpoints, no retry of
blocked cross-runtime operation. Do not make new duplicate owner branches.

Existing roadmap branch merged main locally at 4f294297. No application,
tests, runtime, CI or skill-file changes vs main. One exact historical
review artifact contains 3 trailing-whitespace lines; preserve bytes
rather than invalidate evidence SHA256
4e2d0920239af2875d22d8e1c504c5ba88ffac32580ba4182e9cfd1c4e627c8d.
Other diff whitespace check clean. SIBUR acceptance 3 receipts + separate
review SHA independently rehashed. Structural stage gate PASS. Candidate
skill changes remain in history only, not promoted.

## Boundaries

Historical retirement means closing obsolete PRs while retaining heads,
not claiming every old commit merged. Actual closing receipts separately
verified. Remaining unique code not automatically accepted or merged; next
reviews/CI on exact current base. Product status and existing Spec Kit are
the single authoritative status projection, not a second queue.

## Verified retirement outcome

Initial count corrected to 14 open PRs. PR761,728,727,599,479 CLOSED and exact
remote refs individually reverified. 10 open after adding docs PR771: nine
unique code/history PRs plus one consolidated docs PR. No new worktree or branch.
Canonical audit and DTR checkpoint copies are now included in this existing
docs owner branch; original local archive-code owner remains distinct. The
actual DTR checkpoint includes pending deployment and archive bridge gates;
do not treat historical approval or old CI entries as current admission.
