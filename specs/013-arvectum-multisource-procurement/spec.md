# TA-013 — Arvectum: nationwide web/IT procurement and small-purchase discovery

Status: proposed implementation specification, NOT new provider access, operational release, legal admission or roadmap closure. Baseline 2026-12-27; source d20258d2038920858ba8fe6b504b12550c0f39cd. Owner input: procurement_parsing_dialogue.txt, 27 Dec 2026 (discussion, not provider documentation). The owner's objective is all Russia, notice + all procurement documents, zero new source-access spending, and the existing AI analysis/recommendation. Google assistant suggestions are hypotheses only.

## User stories

- **US1 (P0):** The owner sees open, relevant website/web portal development and technical support opportunities under 44-FZ, 223-FZ and small purchases, with deadline, buyer, price, official link, scope and confidence, automatically in AMC. Existing actual DTR results remain useful during expansion.
- **US2 (P0):** For each candidate the analyst receives the exact current edition, inventory of every published notice/lot/document/position, original bytes where authorized, extracted text/tables and unresolved gaps. No confident recommendation from an incomplete required packet.
- **US3 (P1):** The owner can inspect which regions, dates, laws and marketplaces are actually covered, what failed/was not due, the backlog and source expenditure; expanding coverage does not defeat provider admission or put the existing collector at risk.
- **US4 (P1):** Reuse one source adapter foundation for separate Sionika electrical procurement (TA-014), keeping profile policy, opportunity evidence, budgets, owner tables and decision authority distinct.

## Proven baseline and non-goals

Reuse TA-004 runtime/DTR/DP, TA-006 original recovery, TA-012 qualified discovery, EIS-ACCESS-01, original source and document gates; do not restart these tracks. See [research](research.md) for precise source and operational evidence.

Existing legacy DTR daily reports incomplete discovery for both laws; 0 stored is not zero available. The separately approved official SOAP shadow currently supplies actual 44-FZ scoped result(s) to private AMC with an independent 223-FZ scope. Its proven 77/78 selectors and approved planned closed-date cells 27–29 Dec (not yet observed; first due 28 Dec 03:00 MSK), three competitive 44-FZ notice types plus RI223 purchaseNotice, eight cells/day, one dispatcher, 30-min cadence, no auto retry on UNKNOWN, max two ZIP GETs/tick and 16 distinct archives/cell remain unchanged. 23/42 sparse lane is only staged/planned, not active. Do not replace production, disable legacy or add a parallel provider worker by this spec.

Current checked-in legacy profile ceilings are 50M RUB, preferred 10M; current owner shortlist target is inclusive 2M RUB for **Arvectum**. Version an explicit reviewed new policy; never depict legacy settings as the current 2M filter or silently rewrite them. Separate electrical filter in TA-014. Legal claims, vendor outreach/account registration, paid aggregator/API/credential purchase, procurement applications, representations, contracts and payments are outside scope. No credentials from customer files, hidden endpoints, security challenge automation, proxy/IP/token rotation or WAF/CAPTCHA circumvention. A blocked source is a truthful gap. No claimed 75/80/85% coverage or legal-transition assumption based on discussion.

## Functional requirements

- **FR-001:** Freeze profile rules: positive website/web portal/CMS creation, modernization, support, maintenance, accessibility and hosting where part of the service; OKPD2 exact group boundary 62 (62 and 62.*). Search codes and multilingual/Russian keyword variants independently (OR union), include records without code by relevant text; validate source filters against local screening. Broad group 62 is not sufficient for unrelated IT, licenses/hardware/turnkey infrastructure. Preserve reason, rule version, matched field/position and exclusions.
- **FR-002:** Arvectum owner target <=2,000,000 RUB using exact Decimal; unknown price/currency/units goes REVIEW, not inferred and not zero. Legal mode/lot-level price must be verified; no arbitrary currency conversion. Scope nationwide, remote-ready, assess mandatory on-site, access, SLA, rights, special licenses, 223/44 eligibility, narrow required experience and vendor/dealer/partner authorization; exclude proven sole-source unavailable to open participation and hard blockers, not all ZMO/contract notices. EAT invitations/limited sessions are distinct, never treated as open applications without proof. Reference-building economics: owner labor assumption zero only for requested scenario; direct hosting/domain/license/travel/tax/security/guarantee/cash costs identified and priced only with evidence. No auto bid.
- **FR-003:** Reuse official SOAP 44-FZ PRIZ and 223-FZ RI223 independently. Retain all authenticated listing links in resumable queue; no repeat listing for committed cell, no silent truncation, no duplicate GET or unknown retry. Track cancellations, changes and unexpired notices separately. Reuse exact archived provenance before collecting; region/day/type coverage not inferred from one record or manual search.
- **FR-004:** Target independently admitted current nationwide selector catalog per law. Historical 01–99 is candidate fallback only, not authoritative active list. Actual NSI nsiAllList returns descriptors not selector values; service flag false means other names cannot be assumed callable. Verify official scheme/semantics; 223 timezone with absent offset remains review, not UTC inferred. Maintain denominator of approved work + unknown national denominator, not fake total.
- **FR-005:** Onboard ZMO adapter candidates EAT Berezka, RTS-Market, OTC-Market, Moscow Supplier Portal, regional stores by independently verified vendor clusters (BFT, Keysystems, own/custom; Moscow Region separate candidate). Distinct source/market modes and regional tenant provenance; a common engine is reusable only after contract parity and permitted data/access verified. No assertion of regional membership from discussion.
- **FR-006:** Public contract-register information, completed contracts and sole-source awards may support historical analytics, not open opportunity list. Official tender/auction/quotation or open small-purchase invitation evidence required to mark eligible for application readiness; distinguish public listing from authorized document access.
- **FR-007:** Scope and cost acceptance per source: no new paid access, subscription, paid proxy or cloud inference; existing local tools and expressly approved credentials only. Unknown source cost/access remains NOT_ADMITTED, no trial purchase.
- **FR-008:** Closed-date queue, fair live/history scheduling and active notice retention until positively verified deadline/status/withdrawal. Seed older owner controls (not automatic observed results) via prior authenticated originals or separately approved finite cells; do not force re-fetch of old completed bytes.
- **FR-009:** Source-specific freshness, exact known/unknown counts and observability. Frozen finite acceptance window; no negative claim outside verified scopes. Record current source status vs dated last verified report independently.


## Shared adapter/evidence foundation — TA-013/TA-014

- **FR-010:** Immutable source registry admission record: source ID, authority and tenant/law, official published docs/terms/version, verified allowed read interface and operations, auth class, identity fields, pagination/ordering/cursors, region/code/keyword capability, attachment addressing, cap/rate/Retry-After, retention, cost, scope, owner decision, review SHA. UNKNOWN access or budget blocks network. Candidate sources are not aliases or workers yet.
- **FR-011:** Adapter returns typed source notice, revision, each lot/position, published raw date/time and timezone semantics, buyer/organizer distinction, exact source URL, price/currency/procedure mode, source fields and missing reasons. Evidence binding: original locator, request receipt, parser version and SHA; never copy transient credentials/links into dashboard/Git.
- **FR-012:** Durable write-ahead intent before network; single in-flight actor per governed authority and cross-profile transport where shared. Bounded page/detail/document queues; verify cursor progress and complete inventory; page/size/time/disk/parallelism caps. Disallowed redirect, 401/403, challenge, 429, error/unknown or schema shift stops affected lane (honor Retry-After), no retry loophole via alternate source/account. Clock monotonicity, journal and custody fail closed. Do not re-fetch valid originals solely to refresh clock.
- **FR-013:** Identity key (authority, procedure namespace, native ID, lot) and revision source-bound. Cross-list dedup only validated official mapping; buyer+amount+date/text is review suggestion, not merge. Never join companies' qualification or source statistics. Changed edition invalidates old qualification; uncertain order preserves competing versions / review.
- **FR-014:** Each relevant notice has a complete inventory of all visible attached/published documents, in-card TЗ/specification and all lots/positions; originals collected under admission policy. Per-document identity, name, media/length, original SHA256, revision, acquisition/extraction state and missing reason. Signatures/PKCS7 stay in inventory and retain/hash original if authorized; parse optional for LLM, not pretend signature check. Track distinct inventory_complete (all advertised IDs/dispositions), all_advertised_originals_complete (originals_acquired/advertised denominator) and required_packet_complete (qualification material). Missing optional originals/signatures remain visible; qualification readiness cannot imply all documents obtained.
- **FR-015:** Existing original recovery/decoder pipelines first. Validate content type/actual bytes, size, archives and expansion, path containment, recursion, symlinks, encrypted/corrupt items, AV state; never execute office macros. Originals immutable private; derived text/PDF/OCR/table outputs separate SHA and page/row provenance; preserve Cyrillic filenames safely, .doc/.docx/.xls/.xlsx/.pdf/.zip/.rar/.7z and source HTML/JSON via supported local components, unsupported as gap. Exact caps admitted independently; quarantine unknown or infected.
- **FR-016:** Reconcile inventory per edition; preserve all discovered ref IDs, duplicates and omissions. Prioritize technical specification, procurement notice, draft contract, pricing/requirements; no skip of required originals. Missing, restricted, stale, parse/OCR failure, pending or unverified AV ⇒ explicit gap. Zero attachments is complete only for verified authoritative inventory including in-card content/no declared documents. No confidence from absent listing or expired signed URL.
- **FR-017:** Metadata deterministic prefilter, bounded document acquisition for relevant/review records, local AI after evidence requirements. Every material qualification fact (price, selection mode, deadline, rights, qualification and costs) has page/row/source evidence or UNKNOWN; prompt injection in docs is data, no execution. Structured recommendation REVIEW / NOT_RECOMMENDED / RECOMMENDED_FOR_OWNER_REVIEW, not bid or legal GO. Incomplete required packet blocks the last category even if model is confident; an optional missing original still means all_advertised_originals_complete is false and remains visibly accounted.
- **FR-018:** AMC owner-only typed immutable report and latest/attempt pointer. Separate profile/law/source scope, actual list first, source diagnostics collapsed, current vs stale vs missing, remaining deadline, exact publication/source timestamps and null when unconfirmed. No dashboard network calls/downloads, source list empty only if exact finite scope observed empty; never claim current whole-market empty from partial.
- **FR-019:** Maintain private custody, audit, rollback, resource governor, native Python 3.15.3, existing local storage, local Git plus normal approved CI. Shared worker returns neutral evidence, profile-specific policies and outputs separate. No customer/account data or raw procurement attachments in Git, external contour or logs. Source-only package is not runtime authority.

## Acceptance / Definition of Done

See [plan](plan.md) and [tasks](tasks.md) for staged criteria.

- TA-013-AC01: Baseline receipts for both legacy and SOAP source, intact existing owner table/source policy/rollback, no new calls; identify unknowns
- TA-013-AC02: 100% of enabled authorities/tenants/operations in registry with exact access/cost/rate/scope evidence and owner decision; both companies separate; unknown candidates never dispatched
- TA-013-AC03: Every admitted SOAP cell in ledger with exact scope/terminal/pending reason, no missing list links or duplicate dispatch; natural 27–29 outcome and separate scope counts; archive reuse and stale/unknown/cancel tests; 0 false complete/false empty
- TA-013-AC04: One admitted ZMO source real current finite scope, all attempted pages/items/inventory/required originals accounted for. 100% sampled identities/links/status match originals; insufficient live evidence remains open. Add same gate per additional source/tenant. No fabricated candidate quota
- TA-013-AC05: Versioned policy exact Decimal 2M boundary and unknown case, OKPD2 group boundary/OR, website relevance, vendor/sole-source/invitation/remote rules, positive & negative fixtures; owner manual controls must either exact source-discovered with provenance or individually explicit missing reason; no claim source success absent
- TA-013-AC06: 100% inventory IDs for admitted relevant sample mapped to verified originals or explicit gap, signatures included; explicitly show inventory completion, full advertised originals count/completion, and required packet completion separately; zero fabricated required facts; all recommended rows have complete required packet + cited material facts, ambiguous eligibility ⇒ review. Verify exact raw/derived SHA and edition
- TA-013-AC07: Actual scoped UI rows match immutable source report and latest/attempt clocks; no old/missing report shown fresh, no market zero from partial, no duplicate across aliases without proven map, no raw secrets; first natural refresh confirmed
- TA-013-AC08: Track at least 3 consecutive normal scheduled eligible cycles per admitted formal lane and 7 UTC days of measured availability/latency/lag/cost, actual sample sizes, budgets, source changes and short-cycle latency; retain TA-004 SLO AC03 targets unchanged. Report observed coverage fraction only for proven denominator. Nationwide claim requires independently established all applicable authorities/regions/laws/windows and complete coverage; otherwise explicit scoped partial. No new paid source spend
- TA-013-AC09: Native exact Python3.15.3 source/manifest and normal CI, independent reviewer and owner exact scoped approval; activation/rollback receipt, verify no duplicate scheduling or unknown replay, ongoing guard status. No release from source tests alone
- TA-013-AC10: TA-012 continues its own 15–20 qualified current target and original/independent review gates; no filler, lower count honest and criterion open

All acceptance results cite exact source commit, manifest/receipt hash, reviewer and status. Tests or design alone do not constitute coverage or operational completion.


## Дополнение владельца 31.12.2026 — единый пассивный каталог, разные профили

Это уточнение уже существующих FR-010–019 и DUAL-00, а не третий продукт,
не второй сборщик или повторное проектирование TA/DP. См.
[сводный аудит и последовательность](../../docs/roadmap/DUAL_PROCUREMENT_DISCOVERY_2026-12-27.md#31-декбря--общий-пассивный-каталог-и-фильтры)
и [DTR coverage growth](../../docs/ops/TA_DTR_COVERAGE_GROWTH_PLAN.md).
Первоначальное разделение слоёв закреплено в TA
[Data Platform boundary](../../docs/tender_research/data_platform_boundary.md)
(04.10.2026) и в DP ADR `docs/adr/0001-platform-boundary.md`,
`docs/ARCHITECTURE_V1.md` (04.10.2026, df14e9a).
DP отвечает за получение, оригиналы, извлечение, provenance, коллекции
и общий поиск/индекс; TA — за закупочную идентичность, закон, редакции,
лоты, профиль, предметную модель и решение. Никакой новой базы/индекса.

- **FR-020 (уточняет FR-010–013):** один пассивный корпус всех доступных
  закупочных уведомлений/событий в каждом **доказанно допущенном** scope.
  Сбор метаданных не отбрасывает закупку по ключевым словам, цене, коду,
  профилю, компании или предполагаемой полезности. Если источник умеет
  только обусловленный query, сохранить этот scope как частичный, не
  изображать полный каталог. Public-данные разделяются между профилями
  исключительно по доказанно публичному scope; restricted records и
  attachments принадлежат точной организации/tenant/entitlement. Смена
  фильтра не создаёт второго обхода, не дублирует байты и не выдаёт права.
- **FR-021 (FR-011/013/014):** применить существующий PostgreSQL 19
  Tender Agent/Data Platform-контур и нынешний `procurement_tenders`
  как current projection, а не создавать параллельный реестр. Проверить
  фактическую схему перед миграцией. Каноническое append-only наблюдение
  связывает authority, source namespace/native ID, lot, источник/редакцию,
  raw SHA/time и receipt; official EIS law+registry+lot — отдельный
  канонический alias лишь при доказанном отображении. Native source key
  source+namespace+ID+lot. Повтор точной редакции+SHA идемпотентен;
  одинаковая заявленная редакция с другим SHA — CONFLICT, не overwrite.
  Current выбирается только подтверждённой хронологией. Историческая
  версия, отмена, исправление, протокол и договор — отдельные события,
  link provenance и time; no invented status. Decimal/копейки и currency
  явно, unknown не 0. Attachment ref (source/revision/document ID) не
  равен blob SHA: одинаковые файлы не множатся, ссылки не исчезают.
- **FR-022 (FR-003/004/008/009/012):** source universe и coverage
  отдельно от фильтра/матча/анализа. Технические selectors PRIZ/RI223,
  document/event types, region, closed-date/page/cursor — физические
  срезы доступа; 44/223 law, закупочный способ и legal state — данные.
  Метод извлечь из подтверждённого native metadata/type (44),
  `purchaseCodeName` (223) или других first-party fields; unknown
  сохраняется. Тип XML не равен способу закупки. Контрактные и
  cancellation/protocol events не дают автоматической карточке OPEN.
  Один durable scheduler/authority с checkpoint date/source/region/type/
  cursor, oldest/relevance-independent backlog, fairness, caps и
  сохранённые очереди; source budget не меняется из-за профиля. Показывать
  lag/actual counts, незакрытые scopes и unknown denominator, без ETA
  национального охвата до измерений.
- **FR-023 (FR-017/018):** AMC — фильтруемый поиск по сохранённому
  локальному каталогу: закон, способ, источник, дата/актуальность,
  регион, отрасль/OKPD2, заказчик, текст, price/currency, status,
  tenant-allowed fields и reviewed профили. Один результат может
  удовлетворять нескольким профилям без дублирования процедуры. ALL
  означает "все доступные записи данного scope", не рынок РФ. Новый
  фильтр или ручной поиск не вызывает provider; persisted profile version
  воспроизводим, результаты IN/OUT/REVIEW и причины отдельно от корпуса.
  Out-of-profile запись остаётся в каталоге для последующей фильтрации.
  Rank/AI/recommendation, selected document acquisition и факты решения
  владельца — downstream, существующие TA-015/016 и AWM_PREPARE неизменны.
- **FR-024 (security/migration):** existing mutable latest source
  projection и raw artifacts оставить доступными. До additive Alembic
  migration inventory реальных tables/constraints/RLS/grants, восстановление
  и сухой backfill только по имеющимся source receipts. Не реконструировать
  отсутствующие редакции, не удалять originals или history. Shadow
  readback, exact count/identity/bytes/revision parity, explicit ambiguous
  mapping, tenant auth server-derived; public/private scope rows bound
  through API/SQL and DP collection ACL. Legacy unscoped endpoints не
  доступны SaaS consumer и не конвертируются в public по умолчанию;
  revoked grants немедленно блокируют retrieval. Preserve Deals/manual
  register/SaaS case & tenant decisions, no automatic Deal on ingestion.
  One database, no direct SQL by AMC/ChatGPT, no runtime cutover by spec.

### Добавочные критерии (все OPEN, не закрывают прежние AC)

- TA-013-AC11: exact inventory source universe/admission per public or
  tenant scope, all current slices with explicit unknown/deferred/blocked;
  sources absent from registry not queried. Technical selectors and
  legal procedure method independently verified; no false national
  denominator. Both old 77/78 and legacy history retained.
- TA-013-AC12: offline replay of known archived rows through one canonical
  current+immutable revision model, exact source/lot/alias/SHAs/counts,
  duplicate replay, same-rev/different SHA conflict, cancellation/status
  tests, Decimal/unknown, preserve attachment refs and originals.
  Backfill gaps explicitly unknown; isolated migration readback/rollback.
- TA-013-AC13: two disjoint tenant/public permission matrices and negative
  cross-tenant read/search/aggregate/detail/attachment/cache tests; owner
  role doesn't grant arbitrary tenant scope. No unscoped SaaS endpoints,
  no new data stores, no unwanted registry/Deal/AWM/owner status writes.
- TA-013-AC14: actual AMC local query over canonical IDs, one corpus,
  filters and saved versions reproduce exact subset, simultaneous
  Arvectum/Sionika matches one source identity and separate recommendations;
  changing price/keyword/profile leaves input row/receipt and provider
  request count unchanged. Outside profile remains searchable if allowed.
  Stale/unknown/missing scope visible; no provider request from UI.
- TA-013-AC15: admitted source scheduler only after approved finite pilot,
  natural receipt and recovery: no duplicate request/worker, exact
  checkpoint progress and preserved old receipts, actual observed scope
  vs profile matches, 3 natural eligible cycles + 7 UTC days (AC08),
  scopes/rate/storage/cost measured. No new paid access, no whole-market
  assertion; independent reviewer verifies release and rollback.
