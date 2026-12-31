# Implementation plan — TA-013

Source-only proposal. Use sequential gates; execute no new network operation on basis of this file. Reuse existing Python 3.15.3, storage, source processing and owner UI rather than introduce a second stack. See [research](research.md) and [contracts](contracts/source-evidence.md).

## P0: preserve and reconcile existing product (AC01)

Read current native scheduled receipts and AMC readback; do not trigger a SOAP cycle. Pin baseline source, runtime, scheduler, exact law/date/selector scopes, active profile policy, existing stores and old release rollback. Distinguish legacy daily DTR and official SOAP shadow. Compare current main and old runtime differences, existing roadmap/evidence and attachment inventory. Deliver checkpoint with actual row/coverage counts, no unsupported deployment. Boundary: no extra scheduler, runtime change, database writer or new source calls.

## P1: common source foundation + Arvectum profile (AC02, AC05)

Implement shared source admission, typed evidence/coverage, canonical identity/revision, durable queue, provider-budget interface and profile-specific rule configuration extending existing components (TA-014 consumes same foundation, no parallel registry).
- Use source code `src/modules/daily_tender_run/soap_discovery/` (queue_runner, listing_index, full_queue, generations, dtr_planner, active_shortlist, schedule_policy, official_transport, xml_stream, profile_projection). Preserve consumed APIs and fixture parity.
- Reconcile `config/daily_tender_profiles/arvectum-it*.json` and existing qualification modules; new versioned policy owner 2M, exact OKPD2+keywords union, reasoned hard blocks/review, no silent legacy edit. Owner examples are pinned manual control provenance, never fake source.
- Admission contract per authority/tenant, independent provider terms and official interfaces; proposed zero incremental spend; no paid subscription, unapproved account credential, unknown cap scheduling. Cross-profile same authority authentic transport coordinated, no doubled traffic.
- Reuse deterministic typed formats in [contracts](contracts/source-evidence.md). Test all source/queue/clock/security witnesses offline; independently re-run exact source and fixtures.

## P2: stabilize and extend SOAP EIS (AC03, AC05, AC08)

Reuse approved shadow and 25/26 Dec raw captures. Measure actual natural completion on 27–29 pilot (not force). Verify original retention and attachment recovery. Preserve missing/unknown states; inspect exact per-law time schema/source. Compare prior region registry and current official NSI descriptor proof; actual region codes unknown, service availability false cannot become callable. Preserve finite allowed per-law/region/type/date plan, no unsupported bulk/legacy endpoint.

Design separately staged release to consolidate source/runtime once approved: one scheduler, original 77/78 priority, bounded archival queue, no automatic retry unknown. Narrow next sparse cohort 23/42 44 EF (candidate 27 closed date, not active); historical controls only through exact archived reuse or separately authorized cells. Source-linked active notices retained to confirmed deadline/withdrawal; unconfirmed date remains REVIEW. Select future cohorts based on measured quota/lag and verified official law-specific selectors, not assumed all 99. Track positive/no-links verified vs missing sources. If capacity < intake, publish lag and scope, keep stable existing service; do not force clearance.

## P3: onboarding ZMO first source and later clusters (AC02, AC04)

Order: EAT, Moscow Supplier Portal, RTS-Market, OTC-Market, regional vendor groups with verified tenant mapping. Order is prioritized research only, may change when official access evidence unavailable. Reuse prior project sources and exact fixtures rather than build new adapter before inventory.
1. For all four, produce short admission dossier: operator official links, current terms/robots if applicable, exact public documented or authorized read interface, auth/cost, modes, list pagination, details, inventory, rate/time/caps, known source-region mapping and record identity. Unknown => blocked lane, no source fetch.
2. Pick one admissible source. Build only its adapter against offline permitted fixture. Independent review pagination, current/open vs invitation/awarded, source filters and attachment inventory. Synthetic tests are not external results.
3. Before any document acquisition, implement the applicable P4 custody and safe acquisition/AV/archive negative-fixture gate (T18/T19) using offline evidence; EIS and ZMO requirements are lane-specific. Then one owner decision for finite pilot: source/authority/tenant, read-only endpoint/method, exact query/window, budget caps per list/detail/doc, bytes/storage/time, current credentials approval if needed, stop policy, cost0. Closed/private receipt, no registration or third-party messaging. One real listing/detail and document inventory within caps (not forced to find a candidate); verify original source vs UI on sampled actual rows.
4. If no usable candidate, report exact observed scope and stop; no fake rows. If complete/qualified candidate exists, deliver real evidence packet. Independently verify all pilot rows and docs. Expand next source only with own admission and owner decision. For regional reuse, validate source contract per tenant; do not assume same engine means same terms/IDs/API.
5. Separate bounded operational roll-out only after gate P5; zero added paid spend verified. Preserve unschedulable sources as gaps.

## P4: original documents and qualification (AC06, AC05)

T18/T19 source-only safety foundation precedes the actual P3 document pilot; later qualification uses independently observed acquired originals, never just synthetic fixtures.

Reuse TA-006 and `src/modules/market_intelligence/eis_attachment_acquisition.py`, `scripts/procurement_llm/prepare_eis_original_documents.py`, `scripts/procurement_llm/unified_source_pipeline.py`, `scripts/research/document_decoder/`, qualification evidence and source custody. Reconcile notice/contract/technical spec/positions/in-card content, draft terms, qualification criteria and pricing. Inventory all document IDs including signatures, no silent truncation. Download permitted originals for candidate/review rows only under approved size/count caps, use immutable SHA; gaps remain visible. Use safe extraction, local AV and bounded OCR/parse; preserve page/row/table headers, total/processed page counts, finite confidence and truncation. Every declared nested/unsupported/encrypted/overlimit member gets explicit disposition; partial staged files never READY. Do not execute files or send them externally. Existing analysis queue readiness is EIS44-only; add separately admitted 223 and ZMO preparation and document-completeness proof before claiming generic support. Positive chunks alone are insufficient. AI consumes structured metadata + sourced extracted docs; each required field has provenance or unknown, no invented terms/deadline/dealer rights. Material required missing/unverified => REVIEW. Owner decision separate from model.

## P5: AMC real view and operations (AC07–09)

Reuse current `tender.dtr-soap-owner-latest/1` and source report JSONL binding, don't replace last actual report. Separate richer versioned multisource pointer/attempt status; implement native producer with immutable per-source results and one atomic pointer, profile/law/screening policy and source scope explicit. A47/A48 implement/independently review AMC consumer in Company repo after producer real witness (new ZMO rows require applicable admitted live pilot receipt; incremental EIS uses its already verified source only); private, no provider calls. Table title, buyer, price, deadline, procedure + source/law/region, official link, qualification/document status/reason; source coverage/diagnostics separate. Show manual controls separate from source. Dedupe exact source identity and verified cross aliases, distinguish unknown dates/price and stale report. One live approved release at a time; keep current R3 scope and last pointers; rollback source/reader independently, no duplicate provider writer.

Proposed small-purchase desired 15–30m after per-source documented quota + pilot (not approval). Closed-day SOAP unchanged until admitted change. Schedule/adapters not activated until exact immutable package, dry resource/cost/rule/receipt check, independent GO and owner approval for defined scope. Verify first natural cycle and subsequent scheduled outcomes; no kickstart or automatic vendor replay after unknown. Record actual cost, lag, missed coverage, gaps and older active retention. Continued operation only inside approvals.

## Acceptance metrics and release gates

| Criterion | Minimum independently verified evidence |
|---|---|
| AC01 | Baseline receipts for both legacy and SOAP source, intact existing owner table/source policy/rollback, no new calls; identify unknowns |
| AC02 | 100% of enabled authorities/tenants/operations in registry with exact access/cost/rate/scope evidence and owner decision; both companies separate; unknown candidates never dispatched |
| AC03 | Every admitted SOAP cell in ledger with exact scope/terminal/pending reason, no missing list links or duplicate dispatch; natural 27–29 outcome and separate scope counts; archive reuse and stale/unknown/cancel tests; 0 false complete/false empty |
| AC04 | One admitted ZMO source real current finite scope, all attempted pages/items/inventory/required originals accounted for. 100% sampled identities/links/status match originals; insufficient live evidence remains open. Add same gate per additional source/tenant. No fabricated candidate quota |
| AC05 | Versioned policy exact Decimal 2M boundary and unknown case, OKPD2 group boundary/OR, website relevance, vendor/sole-source/invitation/remote rules, positive & negative fixtures; owner manual controls must either exact source-discovered with provenance or individually explicit missing reason; no claim source success absent |
| AC06 | 100% inventory IDs for admitted relevant sample mapped to verified originals or explicit gap, signatures included; explicitly show inventory completion, full advertised originals count/completion, and required packet completion separately; zero fabricated required facts; all recommended rows have complete required packet + cited material facts, ambiguous eligibility ⇒ review. Verify exact raw/derived SHA and edition |
| AC07 | Actual scoped UI rows match immutable source report and latest/attempt clocks; no old/missing report shown fresh, no market zero from partial, no duplicate across aliases without proven map, no raw secrets; first natural refresh confirmed |
| AC08 | Track at least 3 consecutive normal scheduled eligible cycles per admitted formal lane and 7 UTC days of measured availability/latency/lag/cost, actual sample sizes, budgets, source changes and short-cycle latency; retain TA-004 SLO AC03 targets unchanged. Report observed coverage fraction only for proven denominator. Nationwide claim requires independently established all applicable authorities/regions/laws/windows and complete coverage; otherwise explicit scoped partial. No new paid source spend |
| AC09 | Native exact Python3.15.3 source/manifest and normal CI, independent reviewer and owner exact scoped approval; activation/rollback receipt, verify no duplicate scheduling or unknown replay, ongoing guard status. No release from source tests alone |
| AC10 | TA-012 continues its own 15–20 qualified current target and original/independent review gates; no filler, lower count honest and criterion open |

## RACI and dependencies

Owner Nikita accountable for profile/cost/operational admission and participation decision. A49 responsible TA-013/EIS+ZMO source foundation, collection/qualification producer. A50 responsible TA-014 separate profile, peer review TA-013 exact changes; shared foundation changes assigned once, A50 review not concurrent own changes. A47/A48 Company/AMC consumer and independent verification; A48 roadmap overlay and cross-spec trace; root coordinates one change-owner per source/repo and release. If reviewer wrote code, another qualified independent reviewer verifies. Local source commits and protected CI/GitHub/mirror through normal approvals. Store compact checkpoints with commit/tree and exact receipt status after each stage; no claims of closure with HOLD.

Rollback: before an admitted runtime cutover, snapshot source manifests, exact existing schedule/plist/launch definitions and pointer, keep only one live writer. On failure stop newly admitted lane, restore exact prior approved schedule/source/pointer without rerunning source; preserve intent/receipts and current failure status. Manual reconciliation for uncertain dispatch, never delete originals or history. Resource governor, privacy, account and security admission never weakened. Source-only rollback revert only intended commit; do not discard unrelated worktrees.


## Уточнение 31.12 — один корпус, существующие P0–P5 без дублирования

| Шаг | Существующий этап | Новая проверяемая детализация |
|---|---|---|
| 0 | P0/P1 capability & DUAL-00 | Инвентаризация TA/DP/AMC runtime, актуальных 44/223 per-law NSI, документированных selectors/type catalog, source admission public/restricted и отличия live/pilot/source-only. Не считать fallback 01–99 авторитетным каталогом и не предполагать коммерческий доступ. |
| 1 | P1/P4 local replay | Reuse current `procurement_tenders`, проект additive observation/revision/alias/migration, exact offline import parity из сохранившихся receipts, unknown backfill; isolated PostgreSQL rollback/tenant auth/grant tests за отдельным допуском. DP generic index/source custody, TA semantics, no second DB. |
| 2 | P2/P3 governed intake | Один имеющийся source scheduler, физический checkpoint source/date/region/type/page/cursor, passive metadata across admitted universe; profile rules downstream. One existing admitted source finite pilot only after independent source and owner allowance; no duplicate existing transport. |
| 3 | P2/P3 incremental cohorts | Authoritative denominator and exact documented types incl currently missing methods/events; independently admit next real cohort, budget, natural receipts and gap handling. Fair backlog. No national ETA before capacity evidence. |
| 4 | P5 AMC readside | Versioned query over existing local corpus/filter profile + source coverage vs matches, both tenants logically isolated; use existing owner views; cheap metadata first, selected detail/doc/AI remains bounded separately. No direct SQL/UI provider requests. |
| 5 | P5/recovery | Snapshot preimage, additive rollback without deleting old records, independent denied/stale/failure/recovery readback; first normal receipt and AC08 observation of 3 cycles/7 days; source GO/pilot/deployed actual distinguished. |

Prerequisites and all older gates remain in force; no parallel phase or
new scheduler is materialized by these notes. PA/DP generic acquisition,
TA business fields and AMC consumer ownership remain as defined above.
