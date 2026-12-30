# Finite successor reconciliation after the complete R5/R2 cell

Status: read-only proposal; no production authority, no provider calls,
no mutation of retained source/artifacts, no schedule activation.

Exact read-only census 2026-12-30 20:01 UTC via current stock inspect:
one verified cell of the 29 December 77/78 finite plan. R5 terminal
87bc485d… and R2 terminal a281f746bcb32dc447ad4bac51159dc807b0ac386e2ff4a689cb27e34ba0b59e
remain immutable. Preserve its exact listing ee8efa7793f23c0aa7ba9c73ab152cd958198c6b6dcc5fb0fff236e8edf9addd,
complete-v2.json c88563ab141ef6dd0e6426e746da6f1f8fa024fa2f230914fab84f1a9b479a90
and receipt chain 66ee069409a8600d0bbd4beebf74b1fc823e3c76fb656b95747da8526d92ca5c:
PRIZ / EF2020 / 77 / 2026-12-29 VERIFIED 8/8 archives,
789 inspected XML, zero rejected/pending. No relisting of this cell.

The remaining seven are MISSING; zero verified here is not an empty source.
Current stock fair order, without changing scheduling code:
1. 77 EOK2020
2. 77 EZK2020
3. 77 RI223 purchaseNotice
4. 78 EOK2020
5. 78 EZK2020
6. 78 RI223 purchaseNotice
7. 78 EF2020.

Both-zone closed-day proof: 2026-12-30 23:59:59 UTC / 31 December
02:59:59 MSK — no rollover. At 2026-12-31 00:00 UTC / 03:00 MSK
the stock dry rollover adds all eight 30 December cells (77/78;
EF2020, EZK2020, EOK2020, RI223 purchaseNotice). The old actual plan
e15f7b382baa3eed94542ead9dcf87b3822d74b5454fdcbea1f5761dc784bcb4
is unchanged. Simulated next plan
a900930b834c5773314e6b8d04a1a443102f7d18e5dca6ad0fcc868783aee005
is exactly 16 cells: the retained verified cell plus 15 possible new
first listings. No new date, region, document type or source outside it.
The six unresolved 28 December cells, including the old EZK timeout,
remain independently visible by retained predecessor evidence; no replay
of old links and no substitution of missing historical days.

## Proposed one grouped finite decision (not ready for activation)

Prefer one separately independently accepted owner decision covering
an exact sealed candidate and only these 15 new first-listing cells
from the dual-zone boundary through 2027-01-02 00:00 UTC
(02 January 03:00 MSK). Stock governed 30-minute cadence, max one
cell per tick, effective cap no more than two GETs per tick,
48 ticks per UTC day, stop on review/expired/unknown, no guessed source
limits or automated new generation to escape this first-listing scope.
Every already VERIFIED cell must be skipped. A rate limit or unavailable
Governor is a pause/HOLD, not missing/empty or a request elsewhere.
The previously accepted one-first-sealed-timeout recovery must not be
implicitly expanded by this proposal; retain it only if explicitly
included and independently proven for the exact new scope and bounds.

The original successor dry stage was empty before R5/R2 and cannot simply
be run. Existing prior_trial policy intentionally rejects regular
successor admission. Do not remove that restriction or reopen its
consumed claim. Prepare a disjoint, private stage holding only a verified
seed of the complete cell and exactly referenced content-addressed blobs.
Require full exact roster, nofollow, digest/size, source/target stock
verification, no unexpected generation or unverified archive; immutable
original preserved. Use a new scoped key for new listings, never expose
or transfer old secrets to the model. The completed cell does not need
the old listing decryption key for stock status or original document reads.
Bind the new seed to the old listing, commit and R2 predecessor
terminal. Verify it remains VERIFIED and the new other cells MISSING
before admission; ordinary fair selector must never dispatch the seed.
Keep old historical verified receipts/pointers and old unresolved
evidence separate; do not purport to widen verified coverage.

Before any actual group launch, review exact schedule, lock, non-replay
and max-listing/GET limits across the disjoint candidate; source manifest,
predecessor receipts, durable state and approval identity bound at each
dispatch. In the existing successor implementation the explicit absolute
provider_cutoff is currently supplied only in the narrow one-listing
branch; a grouped finite schedule needs a reviewed child/transport cutoff
at every provider boundary, not just a parent check. Also measure the
listing-to-archive window: ordinary fair lane selection may delay an
unfinished listing across cycles. Do not assert link validity or increase
rate to compensate. A new explicit native approval, if required, remains
a separate gate. No owner authority shall be synthesized from this plan.

## Capacity (not a forecast)

From 31 December 00:00 UTC until the exclusive cutoff at 02 January
00:00 UTC, nominal 96 half-hour slots (48/day). At least 15 ticks for
15 new first listings. If every cell matched the observed example of
eight distinct archives and two per tick (including the listing tick),
60 collection ticks, nominal 30 hours before any resource/error delays.
If 16 distinct archives each (stock maximum before HOLD), at least
120 ticks, nominal 60h; that exceeds the 96 available. A zero-result
listing or actual smaller archive counts may reduce the work; counts
are unknown before the real official listing. One-hour local R2 bound
was trial-specific, not a proven provider expiry or permission to relax
rate. Stock fair selection plus signed-link lifetime remain a real
capacity constraint. No guaranteed completion of these 15 cells,
and no nationwide coverage statement.

A safe owner choice should be sent only after the separate executable
candidate, seeded proof, natural scheduling constraints, independent
GO and rollback are ready. It should explicitly identify the finite
dates/regions/types/cutoff and maximum stock rate; not ask separately
for every ordinary tick within an admitted plan. Actual progress can
then be monitored by native per-cell receipts and stop reasons.

## Exact source candidate implementation (not active)

The finite group has a distinct canonical home/queue inode, explicit
finite-group-only admission and a separate sealed source identity. Its
plan contains both dates statically; the stock closed-day selector
keeps the latter eight NOT_DUE before 03:00 MSK. No mutation of the
original 8-cell plan or replay of the already complete Moscow listing.
A complete private seed is checked against original R5/R2 listing,
commit, receipt and blob hashes, with fresh stock full verification
when constructing the separate stage; every later admission rehashes
the exact immutable roster of both source and target. The original
listing-decryption key is not copied. A new private key is generated
only for the candidate's new listings.

The grouped source verifies the scope, control identity, approval pin,
sealed source and complete seed on every dispatch, shares the historical
predecessor lock, and checks a compact exact ledger of every previously
started cell against the latest journal before a new tick. An unfinished
journal or vanished/changed cell holds rather than silently relisting.
The minimum interval is 30 minutes and maximum 48 attempted ticks per
UTC day. The child receives the actual absolute vendor cutoff and
monotonic cutoff through the existing supervisor; direct transport
checks both before request bytes. The group-only strict-first path rejects
generation and retry authority, archives beyond the stock 16 cap before
GET, and stops immediately after a recorded first failure or partial
member. Recognizable signed expiry is checked at GET admission and
again before request bytes; unknown metadata is not proof of validity
and can only be covered by the explicit grouped first-attempt decision
for original official listing references. No replay or alternate source.

No admission has been issued and no launchd job has been installed.
The proposed schedule has no RunAtLoad and no provider work outside
the exact UTC window. The normal successor path cannot consume this
separate authorization, nor can a copied policy change its path/inode.
The historical 28 December gaps, old frozen predecessor, R5/R2 terminals,
and existing production DB remain unchanged.

R2 hardening keeps the first dormant proposal and its exact manifest
unchanged and binds its canonical home + absence of authority/journal
to the new disjoint candidate. The real strict child checks the exact
16-cell plan digest, rejects a clock regression below the finite START
at every actual transport byte window, and preserves the original
recorded Failure enum on its first failed archive (without another GET).
The legacy-stop recovery policy remains mandatory.

## Actual owner-approved native registration, 30 December 23:28 MSK

Independent exact R2 source/package GO and separate combined owner
approval were obtained for the finite grouped schedule and the native
replacement of the frozen predecessor label. Source 8a297e9e, tree
3a4998e8, exact source manifest
d992f45317e6f29cbacfd3a74b6c204e437bf893373ccf0d30071994e8f7bf1c;
candidate stage manifest
b8bf652ebca58be121c6a29a11dbc45c1658a9dfbb4c12fa636c2846c9077c6e.
CP315 regression 86/86 and independent exact checks passed.
The R1 draft remains dormant. Seed 36 files/16,302,698 bytes verified
against immutable R5/R2 original content; no old key copied.

Actual distinct group admission
fa6fb59adfe8baa1a1fadbe316d21fb5dac224d797f2477851f5cf9d9163ae06
issued after fresh effective cap2, native settings accepted without
network, exact preimages, and owner+IA. Old frozen label was idle and
detached (bootout exit 0), its exact plist
fc8608a29eae0269a2536354f49bd496786624d36818c57de57b24c5216deb50
and HOLD/history unchanged. The new exact plist
11a1dc6293aa193d21b51d9fac5e5da76af1738ddf4dc31b48185f223bdc43ef
was created exclusively and bootstrapped (exit 0), native path verified,
new label loaded idle and old label absent.

Native activation receipt PASS_REGISTERED_IDLE
b390b0735a26c29dd2da5fff514bf0306049724e266a9b014867c806af3fec61.
No RunAtLoad, kickstart, new journal, source intent or provider request.
96 fixed half-hour slots 31 Dec 03:00 MSK through 02 Jan 02:30 MSK,
exclusive cutoff 02 Jan 03:00 MSK. Natural first tick due 31 Dec 03:00
MSK. This is verified registration, not successful acquisition or
overnight completion; actual result must be read from the first native
journal/receipt and subsequent source-safe observations. Source failure,
resource pressure, clock drift or uncertain result remain visible,
and no automatic relisting/retry or wider market claim is authorized.
