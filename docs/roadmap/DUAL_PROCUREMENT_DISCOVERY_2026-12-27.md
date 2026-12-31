# DTR / Tender Agent — two zero-paid-access procurement discovery tracks

**Owner scope 27.12.2026; P0 product direction; planned, not production readiness or queue admission.** Canonical new scope: [machine-readable overlay](master-roadmap.yaml), key owner_dual_discovery_2026_12_27. The pinned historical [master roadmap](MASTER_ROADMAP.md) remains unchanged. Existing checkpoints, APR ordering, statutory evidence boundaries and the one Tender Agent executor/Watchdog are unchanged. This is not a third product or a second collector.

## Outcome and product boundaries

- **Arvectum:** website development and support; nationwide EIS 44-FZ and 223-FZ plus regional small-procurement sources (ZMO). Configurable OKPD2 class 62/subcodes and owner-approved keywords, with current owner price ceiling 2,000,000 RUB when a comparable price is actually known. Preserve source-law/method distinction, unknown price/deadline/eligibility and single-supplier/noncompetitive review; do not automatically recommend participation. [Spec Kit 013](../../specs/013-arvectum-multisource-procurement/spec.md).
- **Sionika:** electrical equipment supply, keyword/position-level screening across declared corporate platforms TEK-Torg, ETP GPB, SIBUR SRM, RTS-Tender and Roseltorg. Normalize item-level specifications, units, ratings and article/model numbers without inventing missing values; use explicit source terms and separate supply from mixed construction/installation or non-target service work. Existing SIBUR/GEH intelligence and Power Quality research remain separate evidence scopes. [Spec Kit 014](../../specs/014-sionika-electrical-procurement/spec.md).
- Both deliver source notice/detail **and complete published document package** with immutable provenance to the existing Tender Agent AI analysis pipeline, then profile-specific recommendation and human decision. AMC is an owner read-side consumer of verified receipts; it must distinguish two profiles, source coverage, freshness and incomplete documentation. No new bidding, signing, account provisioning, public exposure or production permission is implied.
- **Budget for incremental provider access: 0 RUB.** No new paid API, aggregator, paid proxy, paid OCR, paid model or CAPTCHA-solving service. Reuse installed local infrastructure and existing licensed/shared components only within existing rights. Measure actual compute, storage, traffic and owner effort separately; no savings assertion without measurement. A paid/restricted source is blocked with reason, not silently bypassed.

## Existing source evidence versus new qualification

| Source family | Prior evidence retained | Next gate (not yet accepted for nationwide/ongoing operation) |
|---|---|---|
| EIS, 44-FZ and 223-FZ | Existing SOAP-first runner and [EIS-ACCESS-01](EIS_ACCESS_01_2026-12-08.md); current bounded DTR source observations for regions 77/78, finite dates/types, not a nationwide census | Keep live bounded baseline; independently verify each additional region/date/type and checkpoint, revisions/cancellations, attachment inventory and natural multi-profile receipts. No new market-wide zero/coverage claim. |
| EAT Берёзка | Owner names it as ZMO candidate; prior loading/challenge page not proof of list acquisition; official platform guidance must be checked, some flows may be invitation-only | Qualify free/authorized list, detail, attachments, stable IDs, status and accessible procurement universe. Separate inaccessible from uncovered; no assumption of open JSON API or eligibility. |
| Moscow Supplier Portal | [Historical bounded public evidence](GEH_HISTORY_AND_MOS_ZMO_20261115.md), four original details and later 400/402 responses; earlier public UI observations also exist | Re-qualify official public developer/authorized UI scope, list/detail/download separately; paid/refused or auth-required lane is explicit. Historical endpoint is not a current access grant. |
| RTS-Market / RTS-Tender and OTC-Market | Named candidates; any regional concentration and common backend/API are hypotheses | Verify first-party source and exact regions, access terms, list/detail/item/attachment contracts. Shared adapter only after same contract proven, separate profile filters and source-specific identities. |
| TEK-Torg | Official SOAP documentation is a qualification artifact; earlier public market/223 pages had redirect loops, storefront shell alone not data ([GPB/TEK evidence](GPB_ZMO_PUBLIC_DISCOVERY_2026-11-14.md)) | Confirm actual free/authorized published operation scope, corporate sections, list/item/detail/doc access. Do not assume public operation or anonymous credentials. |
| ETP GPB | Earlier first-party SSR/detail/attachment evidence and bounded GEH captures in [GPB source discovery](GPB_ZMO_PUBLIC_DISCOVERY_2026-11-14.md) and [GEH history](GEH_HISTORY_AND_MOS_ZMO_20261115.md); existing [TA-008](../../specs/008-geh-document-closure/spec.md) OCR gap | Reuse existing verified adapters/archive evidence; verify current commercial list/details, platform terms and attachment inventory for the new supply profile. No automatic inference of GEH buyer or unrestricted current API. |
| SIBUR | Existing public registry and separate dated shortlist; [TA-007](../../specs/007-sibur-coverage/spec.md) documentary closure is not runtime or full-market acceptance | Public registry and published procedure number retained; external SRM entry is not direct procedure card. Verify authorized document/position access separately; no account/cookie handling outside admission. |
| Roseltorg | Named corporate source candidate only in new scope | Qualify first-party free/authorized list, exact sections, items, detail and original attachment acquisition; no XHR contract assumed. |

Source URLs, official documentation edition/time, access basis, declared supported scope, actual observed scope and exact tested list/detail/document artifacts belong in the versioned adapter registry. Earlier advice in the attached dialogue (coverage percentages, region counts, API availability, pricing, specific legal transition dates or time windows) is a research hypothesis unless independently proven; do not turn it into acceptance criteria or legal advice. Statutory interpretation must use the appropriate verified source/version and explicit human review.

## Shared foundation: one ingestion/document/evidence contract

Reuse existing source adapters and original-recovery / Data Platform contracts ([TA-004](../../specs/004-runtime-dtr-acceptance/spec.md), [TA-006](../../specs/006-original-recovery/spec.md)); Spec Kit 013 FR-010–019 owns the shared source contract and Spec Kit 014 consumes it. Freeze versioned source registry, access class and finite scope before actual probing. Each normalized procedure/lot includes source namespace + native identifier, source revision/status, publication/deadline timezone/precision, buyer vs organizer, profile match evidence, source URL/time/hash and typed UNKNOWN. Keep each original source receipt and revision; cross-source probable duplicates use controlled links, not destructive merging. Repeated/changed/cancelled notice replay is idempotent, no fake accepted or closed state.

For every selected lot, enumerate **every published attachment and item/document relation** first. Each expected member has source link/identifier, original content or exact reason (unavailable/auth-required/restricted/expired/error/unsupported/not-applicable with source proof), bytes, SHA-256, source revision and timestamp; deduplicated bytes never erase distinct source references. Preserve signature and archive originals (classification is not deletion), safe archive manifest, bounded extraction, MIME/encoding, AV/quarantine where already integrated, parser/OCR derivative checksum and page/table provenance. No path traversal, nested/expansion/size abuse, execution of untrusted files, or invisible dropped attachments. A text parser/OCR failure does not transform missing text into complete evidence. Structured item rows may serve as source material, not as invented attachments.

Reuse-first implementation inventory (source baseline, not actual runtime acceptance): existing EIS original manifests/acquisition and scripts/procurement_llm/prepare_eis_original_documents.py; shared DP adapter src/shared/document_processing.py and extraction/OCR provenance in src/tender_research/rag/data_platform.py; AI queue scripts/procurement_llm/analysis_queue_worker.py and src/tender_research/rag/analysis_service.py. Commercial scripts/research/document_decoder/ is a bounded lab source, not a common active worker. Verify exact supported formats and present caller contracts before extending. Record inventoried, original downloaded, archive expanded, extracted/OCR unresolved, indexed, AI analysed and owner decision as separate receipt phases. Code presence is not live package completeness. Existing AI queue readiness is EIS44-only; 223 and commercial/ZMO require separately reviewed source-preparation and per-document completeness contracts. Positive chunk count is not completeness; successful analysis requires actual model execution and completed source-bound sections.

Separate discovery, detail acquisition, document completeness, text normalization/indexing, and AI inference metrics/queues. Existing DTR profiles and source-specific cursors, retries, locks and retention remain independent; one shared adapter where contracts match rather than duplicate source requests. Full source-package readiness requires exact list/detail revision binding, all expected documents accounted for, source-bound text/positions and explicit failed/unknown/restricted states. Report inventory_complete, all_advertised_originals_complete (acquired/advertised denominator), and required_packet_complete separately; optional missing original remains visible and forbids full-original completion. Partial package may be routed for bounded advisory review only with clear omissions; never a complete or definitive GO claim.

## Dependency order and closure conditions

These are roadmap milestones, not new execution-queue rows or silently reclassified older work.

| Phase | Scope / explicit dependency | Evidence to advance (none of these new phases is closed) |
|---|---|---|
| DUAL-00 | Common foundation: Spec013 shared contract + existing TA-004/006; independent interface/DP review | Source registry schema, deterministic identity/revision/dedup and profile separation; attachment manifest, original/derivative/OCR policy, negative/replay tests; no new paid dependencies. |
| DUAL-01A | Arvectum pilot adapters and qualification after DUAL-00; preserve existing EIS bounded service | Reuse current 44/223 and admit only finite additional EIS cells; qualify one reachable, free regional ZMO list/detail/document adapter at a time after source-specific owner/access checks, exact first-party fixture and live proof only when approved. |
| DUAL-01S | Sionika pilot adapters and qualification after DUAL-00; reuse TA-007/008 evidence independently | SIBUR registry/procedure lookup and exact public/authorized attachments separately; qualify TEK, GPB, RTS and Roseltorg independently, proof of list/detail/positions/docs per access class. A blocked provider does not block independent admitted work. |
| DUAL-02A | Arvectum source-specific finite coverage after each own 01A gate | Explicit versioned geography/provider/date/type universe and crosswalk, coverage denominator by source/region, unknown/uncovered/excluded/restricted reasons, cursor/resume integrity. Short-cycle ZMO polling target 15–30 min only after permitted quota/terms/capacity and actual timestamp measurement; do not force or increase existing EIS schedules under this roadmap. |
| DUAL-02S | Sionika source-specific finite coverage after each own 01S gate | Separate corporate section and position/keyword coverage; target-fit supply vs work/mixed model quality and ambiguous false positives reviewed; free access and registration/qualification boundaries preserved. No inferred goods coverage from shell/page200 or total archive history. |
| DUAL-03A / DUAL-03S | Each profile evidence package after its own 02 + DUAL-00 | Actual set of selected list/detail records with original hashes, complete and incomplete manifests, format/OCR and normalized item evidence, repeat/revision/cancellation and missing-document tests. Existing AI input contract proven and source-cited output with unknowns. No automatic GO, no unreviewed legal or economic decision. |
| DUAL-04A / DUAL-04S | AMC owner read-side after each separate 03, no third collector | Distinct Arvectum and Sionika tables with exact source date, phase, coverage and attempt status; official direct links where proven, generic portals marked as such, no current/absence inference from error or incomplete scope. Existing manual control rows remain separate; actual owner acceptance, no assumed market coverage. |
| DUAL-05A / DUAL-05S | Independent end-to-end operational acceptance after each profile's 04, retained TA-004 gate | Normal scheduled cycles, actual time/latency/load/storage/freshness measurements, per-source failure/unknown retention, documented free-access costs, no regression of existing live profiles or false zero/duplicate paid access; formal release decision separately. |

A profile may advance within its admitted source lane while the other is blocked; shared contract changes receive independent review by both before reuse. Use normal authorized API/public UI/ordinary owner-approved account access only. On CAPTCHA/WAF/challenge, authentication or rate-limit/refusal, stop that lane or follow documented authorized retry/owner resolution; no proxy rotation, fingerprint evasion, hidden endpoints, token/cookie harvesting, access bypass, paid service or credential changes. No unauthorized polling; advance from offline fixtures and exact scope proof to separately admitted bounded real acquisition.

Coverage denominators report scoped regions/platforms/sections and dates, expected vs observed pages/IDs/details/attachments, duplicate/revision and explicit not-applicable/restricted/failed states. Report both source completeness and actual business relevance (the latter requires reviewed filters); no guessed percentages or claims that 0 discovered means no demand. Deduplicate within provider and preserve cross-provider source provenance; avoid counting one candidate in both profiles as two distinct market procedures.

## Retained operational boundaries and current owner read-side

Existing DTR 44/223 EIS recent sealed archive/attempt receipts remain separate (tender.dtr-soap-active-shortlist/1, tender.dtr-soap-owner-latest/1); manual controls are not DTR. SIBUR bounded public shortlist (tender.sibur-private-shortlist/3) with source-slice evidence and published procedure number, official registry page and generic SRM lookup (not a direct card) stays separate from GEH blocked/historical indications. These are bounded read-side observations with independent source/attempt clocks; not current whole-market proof or document-complete Sionika DTR. Future owner views consume the same typed profile/source semantics; no operational write or schedule change follows from this plan.

Preserve [master traceability](../../specs/002-master-roadmap-traceability/spec.md), [stage lifecycle](../../specs/003-stage-lifecycle/spec.md), [SIBUR coverage](../../specs/007-sibur-coverage/spec.md), [GEH document closure](../../specs/008-geh-document-closure/spec.md), [commercial quality](../../specs/010-commercial-quality/spec.md), [paper trading](../../specs/011-paper-trading-validation/spec.md), and all historical IDs/evidence. Do not restart previously accepted bounded work or claim documentary closure implies actual live readiness. New source/AI/document acceptance is additive, no replacement of existing operational or human approvals.


## 31 декабря — общий пассивный каталог и фильтры

**Решение владельца 31.12.2026: уточнение DUAL-00…05, P0 product direction;
без новых допусков, без третьей Spec Kit.** Один общий доступный корпус,
как в агрегаторах, а не отдельный source search под каждый профиль.
Marketplace/API/source authority физически различны; scope per
source/region/closed date/type/cursor необходим для проверяемого охвата.

### Уже было задумано, что реально есть, что остаётся

| Слой | Исходный замысел / источник | Реализация в canonical source и пределы факта |
|---|---|---|
| DP/TA boundary | DP ADR `docs/adr/0001-platform-boundary.md` и `docs/ARCHITECTURE_V1.md` 04.10 df14e9a; TA `docs/tender_research/data_platform_boundary.md` 35178185 04.10, ownership audit 5becf696 11.10, DP consumer boundary b083c09 09.10 | DP owns acquisition/extraction/provenance/search/collection; TA owns law/revision/identity/profiles/decisions. Не второй индекс/DB. |
| DTR | [Октябрьский MVP](../product/Daily_Tender_Run_and_iPhone_MVP.md), versioned saved filter→dedupe→screen→selected docs & AI; [исходный план расширения](../ops/TA_DTR_COVERAGE_GROWTH_PLAN.md) | Код `soap_discovery/profile_projection.py` применяет screening downstream к neutral Snapshot.for_law; `full_screen.py` группирует revisions по law, bounded pilot. Это подтверждённый source принцип, не production-каталог всех источников. |
| Shared foundation | TA013 FR010–019, TA014 эквивалент, DUAL-00, `scripts/research/source_catalog.py`, `source_admission.py`; MI existing evidence/cursors/backlog | Registry/permission logic scoped by profile/org/tenant in current source. Нужна explicit neutral **public** authority scope; restricted records остаются за точным tenant admission. Не пересобирать MI/DP. |
| Canonical store | Existing `procurement_tenders` plus customers/documents/chunks/raw_artifacts, manual register/Deal and SaaS case/tenant decisions | Текущая mutable latest projection source+external_id, нет доказанного immutable history всех editions/tenant-aware common catalog; DTR run items смешивают run/profile state и не corpus. Нужен additive migration/replay, а не повторный DB/index. Legacy unscoped endpoints нельзя открывать SaaS. |
| Source runtime | EIS 77/78 finite PRIZ EF/EZK/EOK + RI223 purchaseNotice; GPB/SIBUR и Москва — отдельные ограниченные pilot/dated evidence | Исторические и restricted/неподтверждённые источники имеют различную область. EAT, RTS/OTC, TEK-Torg, Roseltorg и другие candidate admission не означают connected full dataset. Свежий поиск по всему рынку не подтверждён; оценка national coverage и скорость неизвестны. |
| AMC | Existing owner DTR and source tables, отдельные Arvectum/Sionika views, TA016 canonical register | Нужно unified logical query/facets и отдельная сводка реального source universe/coverage. Пользователь получает все разрешённые локальные записи, фильтрует их без source requests; actual unified view/ACL ещё не приняты. |

### Дельта, не новый стек

Точное определение shared passive corpus: сохранять source metadata всех
procurements внутри допущенного public или ограниченного namespace
независимо от коммерческого match; не путать с безусловным скачиванием
всех файлов. Необходимые документы/AI остаются downstream. Canonical
current projection `procurement_tenders` и append-only source revisions
(identity authority/native source/namespace+ID+lot, official EIS
law+registry+lot alias только с доказательством, same revision/different
SHA CONFLICT). Decimal/копейки/currency, unknown explicit. Original
encrypted SSD / DP authorized collections and source index; reference
document identity/revision != dedup blob. Preserve Deal/manual registry,
SaaS cases/tenant decisions, no auto Deal/owner decision. Source legal
method facet independent of physical document/event selector; 44 method
native metadata/type, 223 `purchaseCodeName`; unknown preserved.
Legacy unscoped interfaces are not SaaS API.

One governed scheduler/authority, durable date/source/region/type/page/
cursor and budget/backlog, old source cursors and MI intake reused.
Source universe documented by exact current first-party
registry: per-law NSI, type catalog, no fallback 01–99 denominator.
Historical ZKESMBO/ZPESMBO, cancellation/protocol types are candidates
until separately admitted; contract/event does not imply open procedure.
No bypass/paid access, re-fetch existing originals or new collector on
profile change. Source counts actual vs profile match counts, independent
clocks, exact gaps. Illustrative 99×4=396 theoretical cells/day versus
48 tick/day limit, not measured cell throughput or national ETA;
natural budgets/denominator must be verified first.

Sequentially refine existing gates: 0 P0/DUAL-00 actual capability +
source region/type universe; 1 P1 local replay, additive existing schema,
public/restricted source contract, immutable history and tenant tests;
2 existing DUAL-01 one-source finite admitted scheduler; 3 DUAL-02
incremental cohorts/missing methods; 4 DUAL-04 AMC filters/coverage on
local query, maintaining DUAL-03 candidate file/AI workflow; 5 DUAL-05
recovery/natural cycles, actual independent acceptance. Source-only,
pilot, deployed actual and owner-authorized action are separate statuses.
All added TA013 AC11–15 / TA014 AC11 OPEN; no queue or old milestone is
closed or restarted by this amendment.
