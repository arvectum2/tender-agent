# TA-AMC-END-TO-END-01 · P0 DTR source recovery

## Actual bounded status on Mac mini

30 December, 21:18 MSK, ARC read-only. The scheduled SOAP shadow is
separate from the old daily DTR job and its status reader. The source
publication is 29 December, 06:09:04 MSK, digest
595abe898c257ee3da67a409cc89de2c0c0af631fcf25a7c7cad289ddbadd3f8.
The shadow wrote HOLD on the 29 December 06:08:46 MSK tick. In that
tick the archive journal of PRIZ 77 / 28 December /
epNotificationEZK2020 recorded one DOWNLOAD_TIMEOUT after two of
three archives verified. Its first retry was backoff-pending at that
point. The legacy wrapper deliberately classifies any pending retry as
source review and stopped the whole shadow. Subsequent
STOPPED_OWNER_OR_REVIEW receipts are interlock reads, not SOAP errors
or new attempts.

| DTR scope | Verified in retained report | Verified in all closed approved dates including unrolled 29 Dec |
| --- | ---: | ---: |
| 44-FZ | 10/14 | 10/20 |
| 223-FZ | 4/6 | 4/8 |

Four earlier admitted cells are included on both sides. The current
plan tail stopped at 28 December and the eight approved 29 December
cells never rolled (6 PRIZ and 2 RI223). Oldest unverified day: 28
December; 12 pending archives in the newly started cells of the
retained report. Some cells were never listed; they are not empty
results. No same-day, nationwide, cancellation, or current market
completeness proven. Old scope: 77/78 only, three competitive PRIZ and
one RI223 type, 27–29 Dec, no provider operation after
2026-12-31T00:00:00+00:00. The old daily run exit 20 and status-sidecar
UNAVAILABLE remain separate. Installed readback checks the old
release and schema 128, so updating its exact release/schema binding
is distinct from resuming collection.

## Exact candidate behavior

The original pinned policy has no recovery_mode; its existing stop
behavior stays unchanged. A separately staged and admitted shadow
policy may set recovery_mode "one-first-sealed-timeout". It is neither
enabled by this commit nor a command to alter the existing HOLD.

On exactly one validated first archive timeout, an intact sealed
listing less than one hour old and no competing review/resource/
provider-pause condition, the scheduler preserves the backoff.
Before dispatch it rechecks the expected current cell under the
stock queue lock. It passes a claim for exactly that historical
failure and archive into the same worker. The worker checks the claim,
the immutable listing, index, parent failure, due time, budget one,
and same generation again; only the exact GET is eligible.
No POST, refresh, parallel collector, bypass, update to another
archive, read of credentials into output, or additional attempt.
Timeout again, expired/unrecognized/ambiguous outcome, provider
Retry-After, 429, TTL, changed snapshot, foreign scope, old HOLD or
missing receipt stay held. Existing generation and receipt format
are preserved. The old 29 December link is already outside the new
one-hour safe source ceiling; no replay is proposed.

The read-only entry point is scripts/ops/review_dtr_shadow_recovery.py.
It requires the admitted local policy digest, exact terminal and
latest identity, and rehashes original report and active shortlist.
It distinguishes missing, pending, timeout review, due but unrolled,
not yet due, no closed evidence, and verified by law/region/type/day.
It declares no new live authorization; it neither changes the
schedule nor produces or consumes a candidate in AMC.

## Nationwide capacity and concrete continuation

The existing official descriptor snapshot has 249 descriptor
definitions, not regional values. Its nsiCustomerRegions service
delivery flags are false. The 99 historical region selectors are
not validated current scope for both regimes; no inferred nation
roster, credentials load, proxy or unsupported wildcard. At only
77/78, eight new cells per closed day use at least eight of the 48
daily admitted ticks, before archive work and waits. Hypothetical
99 codes for both laws would be 396 new listing cells/day, a deficit
of at least 348 ticks/day at the old ceiling and nine days minimum
for one day of listings. This is arithmetic, not a measured ETA or
an approved rate increase. Also keep already-connected commercial
sources in their existing authorized profiles; a healthy GЭХ or
SIBUR technical job is not EIS coverage or automatically an Arvectum
match. Neither procurement price/filter rules nor Sioniki were
changed here.

Preserve all old plans, partial archives, telemetry and active
shortlist. For the subsequent production candidate, first obtain
independent review of exact source+stage, verified allowed regional
inventory per law (or explicitly admitted finite evidence-bound
cohort, never assume nationwide), exact dates and authorized
provider/capacity policy. Reuse the single governed scheduler and
reconcile the original 28/29 gaps from retained evidence where
possible; never remove the existing HOLD or replay the old timeout
to unstick the panel. Stationary status readback and any AMC
writeback remain separate. Continue only with authorized source calls
and measure actual throughput and coverage before expansion.

### Source inventory projection

scripts/ops/review_dtr_regional_registry.py recomputes the descriptor
availability flags from the retained exact ZIP and binds the separate
historical registry Git blob, native report, plan and policy digests.
Both historical and descriptor-only entries have zero finite scheduled
cells; historical selectors remain diagnostics, not permission. The
finite lane registry splits exact scope by law and document type, with
an expiry and a separately displayed interlock: retain verified,
reconcile attempted/unknown, and do not convert an unrolled day into a
provider operation. Any future preview queue is non-dispatchable,
prioritizes recent closed days with distinct-law balance, and shows the
bounded budget and non-listing reserve (16 of 48 ticks used only for
this planning scenario; no new rate or time granted). No new scheduler
or automatic registry inclusion. A new narrow type/region cohort from
TA-013 is still a candidate, not proved eligible merely because the
same two-digit code appears in the historical measurement.
