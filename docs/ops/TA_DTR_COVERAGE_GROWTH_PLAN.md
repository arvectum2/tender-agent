# DTR coverage growth: evidence-first and active notice retention

## Verified now; do not restart the pilot

Approved shadow: selectors 77 and 78, competitive 44-FZ types EF2020,
EZK2020, EOK2020 and RI223 purchaseNotice; eight cells per closed day
27–29 December 2026, no calls after 31 December 00:00 UTC. One writer,
one approved transport, existing Governor, max two archive GETs per
invocation, 16 distinct archives per cell. Unknown is HOLD, not empty.
Preserve four verified 25–26 December cells and their unexpired notices.
The first natural 27 December report succeeded with no new eligible
cells before the day closed. Do not re-list verified cells merely to
refresh a report clock; the older HTML job is not SOAP collection.

## Catalog provenance

Historical commit e72b3b7f5ac02ed5a3fa1d9116a26f458b646b15 contains:
- samples/capacity/eis-org-region-registry.json (SHA-256
  bb9423bfb8a77b96d29f341770b08edb0a5c29fa4f264bddf80e5cceea10857b)
- scripts/capacity/get_region_registry.py (SHA-256
  9cb22b00673611ce7901ea96289f53aa090217059b30ac8d7371835ce3ee0abe)
- samples/capacity/arv-009-rolling-window-storage.json (SHA-256
  cb950f539833021bba6f13ad92891fb938b8ba7c9bb0d1a329c637c0d8432445).

The registry lists 99 codes (01–99) and labels them KLADR canonical,
previously verified. The script sets precisely that label in a coded
fallback when no provider regions were parsed, without preserving an
original reply. This is a historical operational candidate list, NOT
current authoritative EIS NSI proof. The July storage report records
2970/2970 completed 44-FZ cells (99 ×30 days, no source errors). This
shows historical operational selectors including 42, not current
jurisdiction semantics, active validity or 223-FZ acceptance. October
and December exact archive evidence pins 77/78 in both regimes.
Do not infer that a buyer's code determines an archive slice.

The existing client implements getNsiRequest (nsiCode44 and nsiKind,
default nsiAllList/all); the dedicated getNsiOrgRegion operation is
not verified. Before any catalog request:
1. Pin current official XSD/instructions and exact catalog selector.
   Confirm applicability to PRIZ and RI223 and territorial semantics.
2. If no original retained, obtain separate authorization for one
   official catalog retrieval over the existing authenticated TLS
   connection, subject to normal rate and size guards. Do not invent
   a selector, request a broad unbounded dictionary or use a retired
   endpoint. Do not infer authorization from this document.
3. Preserve original receipt and archive hash, retrieved UTC, schema,
   code identity, active status and source scope. Reject duplicates,
   fallbacks and ambiguous data; publish only safe derived catalog
   metadata; separately admit each law's approved code list.

## Active notice history and daily intake

A day-of-publication feed is not a search of all still-open procurements.
Retain exact source snapshots and deduplicate by law/notice identity
with validated revision ordering. Preserve non-expired cards as new
cells arrive; recognize cancellations/status only from verified evidence.
Unknown source cannot close a card. For naive time fields use review-only;
never infer UTC. Legal status and eligibility remain unverified.

Two real manual controls motivate earlier historical seed cells. The
dated cells are missing in located authenticated source indexes and
targeted local procurement folders; manual findings are not DTR data.
Prefer any locally retained exact law/region/type/day/receipt + rehashed
original bytes; current edition requires separate positive evidence.
A known-number lookup can enrich a card but cannot establish regional/day
coverage. When missing, record missing, not empty.

In the next separately approved release, seed earlier closed days
through the SAME governed scheduler, not ad-hoc calls or another
collector. Start with two exact historical control cells. Preserve
current R3 scope and verified finite history by immutable reference.
Use one exclusive dispatcher (one live+history lock, shared Retry-After,
resource admission), typed cell ledger and original listing identity,
no duplicate listing/GET. Explicit sparse seed cells must not inflate
a rectangular denominator. Reserve measured slots for fresh dates to
avoid starvation behind history; use spare admitted slots for backfill.
If throughput is below intake, show lag rather than raise unapproved
traffic. Seek one scoped approval for finite expansion, not each tick.

For a longer seed use a planning horizon such as 30 closed days and
extend based on evidence of older active/cancelled records. Thirty days
is not a guarantee that all lawful procurements expire within that time.

## Capacity and nationwide sequencing

Daily listing cells = 3 × admitted 44-FZ codes + admitted 223-FZ codes.
The current 30 minute cadence allows at most 48 invocations/day, eight
fresh cells/day. That leaves a theoretical 40 invocations before
multifile/resume/Governor cost. With two codes, 30 closed days imply
240 cells minus exact prior verified ones (e.g. four history cells).
If one invocation per cell and fresh eight/day intake were maintained,
236 historical cells take at least six days. Optimistic lower bound,
not a measured ETA.

If eventually all historical 99 codes were admitted independently for
each law, 396 new cells/day (297 44-FZ, 99 223-FZ), at best 218 seconds
average per completed cell, 8.25 times the 48-tick/day maximum. Archive
work may take several turns: two exact 25 Dec listings yielded 5 and 7
archives respectively. Do not infer a market-wide ratio or quota.

Expand only after the approved 27–29 pilot completes or is honestly held.
Measure per-law/type completion throughput, ZIP count distribution,
oldest unresolved date, actual 429/Retry-After, resource pauses, storage
and source availability. Select admitted cohorts/cadence using provider
rules and measured reserve, never parallel credentials, endpoint
switching, token rotation or extra retries to raise throughput. Pursue
official bulk data only when documented, no unsupported wildcard.
If capacity remains below target, expose actual covered denominator,
missing cells and oldest uncovered date, not whole-Russia completeness.
Preserve the actual owner shortlist and follow existing DTR acceptance
criteria for permanent runtime cutover without replacing the working
shadow unnecessarily.

This plan authorizes no provider operation, production source, schedule,
data, database or portal change.

## Proposed next finite coverage pilot (not authorized)

Once the existing shadow's approved window is complete, or under a
separate coordinated scope release, use four exact closed-date source
cells as a bounded functional control and small geographic expansion:
- PRIZ EOK2020, historical selector 42, 16 December (an owner's earlier
  relevant control notice, exact archive membership not guaranteed).
- RI223 purchaseNotice, proven selector 77, 24 December (earlier
  publication control, current revision not guaranteed).
- PRIZ EF2020, historical selector 23, 25 December (existing business
  reference region, Krasnodar).
- PRIZ EF2020, historical selector 42, 25 December (Kuzbass recent
  relevance scope distinct from the older control).

No inference that a historical selector is currently valid or that a
buyer must belong to the selected archive. Only actual verified receipt
and XML scope will establish successful observation. The 23 and 42
candidates are 44-FZ only; do not add them to RI223 without evidence.
At most four distinct listing POSTs, 16 distinct archive GETs per cell,
64 total maximum, at most two GETs per stock invocation, existing
Governor, existing rate-limit and unknown-state holds, no automatic
retry or re-list. That is a finite upper bound, not a target traffic
volume. One shared dispatcher and spare capacity after preserving
fresh 77/78 work, no overlapping collector; stop and show uncertainty
on negative or ambiguous source outcomes. A validated historical plan
does not make the current source catalog verified and does not
constitute operational authorization.

A distinct possible fresh-date extension is two EF2020 cells for the
first newly closed day, using historical 44-only candidates 23 and 42.
The existing approved 77/78 work has absolute priority; no additional
dispatcher, no source request while existing due work is unresolved,
and no higher traffic than the existing approved Governor and spare
invocation capacity. The finite extension would need a separate
scope/candidate approval and exact proof for each new selector.
This is not authorization to run the historical control cells or to
extend 223-FZ into those regions.


## 31.12 — пассивный общий каталог и расширение физического охвата

Тот же DTR source foundation, без нового collector или source-specific
фантомного KPI. Технический EIS scope состоит из authority/law,
region/selector, closed date, document/event family (PRIZ EF2020,
EZK2020, EOK2020 и RI223 purchaseNotice именно pilot). Legal procurement
method — нормализованное поле, не тождественное типу XML; извлекается из
native 44 metadata/type и 223 `purchaseCodeName` при подтверждении,
остальное UNKNOWN. Исторические ZKESMBO/ZPESMBO и протоколы/cancellation
семейства не имеют здесь live admission; события отдельны от закупочных
карточек. 77/78 не вся РФ. Сначала authoritative per-law official NSI
регионов и documented type catalog; исторический fallback 01–99 не
допустимый знаменатель.

Планировать date/source/region/type/page/cursor и трафик независимо от
профилей; после однократного сохранения каждой допустимой source revision
локальные правила/filters отбирают результат, не переоткрывая источники.
Один имеющийся scheduler/authority, oldest backlog/fairness и durable
checkpoints; UNKNOWN/HOLD без re-list, budget/rate/bytes/cost per source.
Технический счётчик universe/observed/pending/unknown независимо от
profile match и selected-document analysis. Иллюстративное 99×4=396
cell/day превышает действующий максимум 48 tick/day; ни один tick не
обязательно равен одному verified cell, значит нет национального ETA или
знаменателя. Истинные квоты/каталог и измеренные естественные циклы
обязательны. Никакого изменения текущих допусков или новых API вызовов
этим текстом. См. TA-013 FR-020–024, DUAL-00/02 и DUAL roadmap 31.12.
