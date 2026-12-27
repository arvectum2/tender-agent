# Daily Tender Run: transition from public HTML discovery to official SOAP

## Known facts and approved scope

The installed older daily 44-FZ/223-FZ job currently uses public HTML;
source unavailability is not an empty result and is not evidence that SOAP
failed. The configured native getDocsIP client uses the authoritative new
integration host with verified TLS and no proxy. Separately authorised
one-cell witnesses on 26 Dec confirmed actual archives for PRIZ and RI223
in region 77. Neither cell proves wider geographic coverage, late events,
cancellation completeness, or bid eligibility.

Treasury's [official announcement on automated access](https://t.me/gis_eiszakupki/3393)
recommends the machine-readable service; its [integration domain notice](https://t.me/gis_eiszakupki/2579)
identifies the replacement host. The linked [provider instruction](https://zakupki.gov.ru/epz/main/public/download/downloadDocument.html?id=41500)
was not available to the research client. The existing, verified
getDocsByOrgRegionRequest contract is one orgRegion, one subsystem, one
document type, one closed exactDate; its response already batches many
notices in one or more archives. Neither a multi-region wildcard nor a
nationwide bulk archive or exact provider quota is verified. Exact-number
document retrieval enriches known records and is not a discovery substitute.
Do not change host, proxy, TLS validation, request shape, quota or retry
policy based on an assumption. No new provider operation was used to size
this plan.

The exact previously evidenced internal EIS region codes are 77 and 78.
Source: data/market_intelligence/power_quality/eis_coverage_20261025_extended.v2.json,
monthly verified slots aggregated by region and subsystem: 77 PRIZ 6,
RI223 7; 78 PRIZ 4, RI223 4. Those are historical slices and do not certify
current coverage or an exhaustive region registry. Nationwide remains a
target: obtain and independently pin an authoritative EIS orgRegion list
per subsystem before enumerating it. Do not enumerate guessed codes.

## Request and throughput budget

Starter contracts are three supported competitive 44-FZ notice types plus
one 223-FZ notice type. With R44 and R223 approved code counts the daily
denominator is 3 R44 + R223 new listing cells per closed day, plus the
archive GETs discovered for those cells. First two closed days require
twice as many cells, not twice the ongoing daily intake. Same-day content,
cancellations, clarifications and protocols are separate missing evidence.

| Shared region-code scenario | 44/day | 223/day | Total new listing cells/day | Two-day seed |
|---|---:|---:|---:|---:|
| 77 only | 3 | 1 | 4 | 8 |
| 77 and 78 pilot | 6 | 2 | 8 | 16 |
| Illustrative 89 codes per subsystem (not verified) | 267 | 89 | 356 | 712 |

One logical new cell is one listing POST, then the provider-announced
bounded archive GET work. Two 26 Dec observed cells were one GET each. Later exact closed-day cells
in both regimes yielded valid listings over the previous two-link cap.
The retired finite helper dropped the listing before committing it and
did not fetch any archive. That is an incomplete source, not a zero
result. Do not extrapolate a request-to-archive ratio or a quota. Schema-2 queue admits one eligible
cell per stock invocation, with an existing resource governor typically
allowing up to 2 archive GETs in normal mode, 1 in reduced, and 0 when
paused/stale; exact stock guards, locks, Retry-After and reconciliation
remain authoritative. The earlier proposed 30-minute cadence caps the
steady-state best case at 48 cells/day before holds, partial cells and
resume visits. 356 new cells/day would require at most ~243 seconds per
successful new cell averaged over 24h even in the perfect case. Measure
actual successful throughput, provider allowance, 429s/pause durations,
archive sizes and lag before proposing a wider schedule. Never use
parallel credentials, endpoint switching or automatic extra retries to
raise that rate.

## Rollout, queue and cutover

1. **Recover the exact controlled cells with the durable queue:** Use
   `scripts/run_soap_full_queue_pilot.py` for a separate pinned schema-2
   single-cell plan per source witness. Preview is offline by default.
   One newly authorized listing POST per affected cell is necessary
   because the old helper preserved only the attempt record, not usable
   links. Keep historical failed receipts. The pilot seals every listing
   occurrence and its distinct task list before any archive GET.
   One invocation permits at most 2 GETs and always obeys the live
   governor. A bounded pilot permits up to 16 distinct archive GETs
   per cell; if the listing exceeds that, it is retained and the pilot
   stops rather than silently truncating it. Cooperative pilot lock,
   exact plan hash, exclusive attempt marker, and existing stock per-call
   admission are mandatory. Stop on retry or expiry evidence, foreign
   state, uncertain results, and observer/approval limits. Re-running
   the same cell continues only from its persisted authenticated
   listing; it never automatically re-lists, changes credentials,
   or retries an archive request. No database or bidding actions.
2. **Measure a wider shadow pilot:** approve an exact region77+78 finite
   plan and the corresponding fresh-day schema-2 writer. Single native
   collector, existing governor, separate secure queue-key custody and
   independently verified backup, existing leases/STOP and no writes to
   production DTR, ETP, procurement submission, or publication. Pending
   archives resume in the established queue; immutable generation
   receipts preserve prior verified data. Prioritize oldest closed day,
   least-served law/type lanes, then continuation and approved regional
   order. Holds or rate limits take precedence over ordering.
3. **Increase coverage only from evidence:** verify each authorized
   provider code and region/type denominator; review oldest misses and
   fresh throughput together. Carry unresolved windows forward, never
   silently skip, relabel or mark an unknown cell empty. Expand cohorts
   only when measured completion exceeds their intake, with adequate
   reserve. Persist exact per-profile scope and nullable counts in the
   existing immutable screening REPORT.json; a 44-FZ success must not
   promote a missing 223-FZ source, or vice versa. Partial positive rows
   remain distinguishable from an empty observed scope. REPORT.json
   legacy counters are counts of rows actually screened, not source
   completeness. Consume the explicit profile coverage ledger.
   Retain earlier verified cells when adding fresh days:
   `scripts/advance_soap_queue_daily_plan.py` defaults to dry run;
   separately authorized apply archives the exact prior plan and appends
   only the immediately next closed day without touching archives or
   contacting the provider. Run under the same cycle lock and retain
   the old first day so that active older notices remain visible until
   their deadlines. A filtered owner list, `active-shortlist.jsonl`, is
   issued next to `REPORT.json` (hash is pinned by the report) and is not
   a bid action or proof of external legal status. Distinguish
   `OBSERVED_CANDIDATE` from `NEEDS_REVIEW`. Never invent a UTC
   offset, legal buyer, or price. Current 223 archive date fields may
   contain a naive local time; in the absence of explicit source
   semantics or independent verified timing keep the deadline unknown.
   A missing recent cell never proves that a retained candidate vanished
   or that there are no tenders.
4. **Switch daily DTR separately:** bridge admitted, revision-bound
   SOAP evidence into the existing profile screens under an explicit
   source selection release; preserve last good and present incomplete
   coverage as a failed/partial discovery, never 0 absent tenders.
   Do not automatically fall back through an interactive public-site
   challenge. No parallel DTR writers, bid or downstream write can be
   triggered merely by a scoped SOAP receipt. Exact candidate, prior
   launcher/runtime rollback, standard CI, three independently verified
   natural dual-profile runs, and the existing seven-day timing evidence
   remain required. One operator-only source observation is not a cutover.
