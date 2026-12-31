# TA-014 — План реализации (порядок, зависимости, приёмка)

**Source-only planning.** Python 3.15.3, Mac mini ARC-first и локальный Git.
Beelink может исполнять переносимые read/parse jobs лишь после проверки
Python/transport/storage и отдельного штатного handoff. Reuse TA-013
FR-010–019 shared contract, TA-001/006/007/008, ARV-067 offline matcher;
no current runtime edits. Не создавать другой продукт/DB/LLM stack.
Один ответственный за shared foundation, один writer per scope; разделять
budgets, profile и credentials между компаниями.

## Фаза A — исходная карта и P0 сохранение действующего

1. Pin exact local/GitHub state, existing SIBUR/GEH runtime/receipts,
   source inventory, source clock and row identity. Проверить старые
   V1/V2/V3 read contracts и daily задачи. Принять GEH natural receipt
   отдельно, не повторять незавершённый запуск. Зафиксировать owner
   decision о sionika-electrical, бесплатном доступе и product/business
   role. SS-004 unknown сохранять. (AC01/02)
2. Shared foundation из Spec013: source contract, custody, cursor,
   section identity, stop/retry, typed coverage, immutable archive,
   provider caps/privacy. TA014 не дублирует реализацию, проверяет
   отдельный профиль и negative cross-company regression. Existing
   EIS/DTR и SIBUR/GEH не переносить в новый writer. (AC01/02/04)

## Фаза B — offline отбор, positions и document evidence

3. Versioned keyword/profile: SS groups и repo ontology, отдельно
   owner-supplied equipment catalog и официальный classifier. Labels,
   fixture pins, negative contexts. Pure unit/replay no vendor/DB,
   private actual historical witness; overload/ambiguity review.
   Unknown code/competency — review, не OUT/GO. (AC03/05)
4. Reuse attachment inventory, byte store, document role и original
   recovery/DP; typed all-document manifest, AV/quarantine/lineage;
   separate inventory_complete, all_advertised_originals_complete with missing
   count and required_packet_complete; missing originals stay visible. Reusable extraction и position projection,
   не заменять original text/table summary. Fixture: saved authorized
   original/synthetic format; archive corruption/bounds, every member explicit terminal state;
   separate extraction completeness with page/member denominator and
   finite calibrated OCR confidence; preserve old bytes. (AC06/07)
5. Reuse AI/DP evidence interface: tenant provenance, immutable input,
   source SHA/locators, partial packet, локальная model/budget, idempotent
   ingest, no bids. Existing worker readiness rejects unprepared commercial/223; design
   reviewed preparation contract, not bypass. Один read-only local E2E replay на already acquired
   scope; no legal admission. (AC08)

## Фаза C — независимые source lanes, одна за раз

6. S01/S02 SIBUR/GEH: **не новый collector**. Read-only sidecar
   классифицирует supply/works, documents/positions по stored scope.
   Existing V3 cards и GEH natural-cycle contract не менять без
   independently verified optional schema. No duplicate writer.
   (AC02/05/06/08)
7. S03 SAP SRM: verify approved legal entity/access scope и normal
   workflow; begin saved XLSX, no login/export. Только после отдельного
   разрешения explicit documented read-only packet. Generic portal
   не direct card, unknown access pauses lane. (AC01/04/06)
8. S04 ТЭК-Торг: official API doc, sectionCode/time/page/denominator,
   free terms/permission list/detail/positions/docs. Redirect/JS shell
   не результат. Pure mock documented shape; one finite owner-approved
   source packet after gate. Evidence one section not all ETP.
9. S02 GPB broader commercial: official docs and lawful read path
   per section; reuse GEH connector if compatible. Distinct etp/gos/
   market research/sale. No competition with GPB writer/queues.
   Advertised API not presumed callable.
10. S05 RTS Tender, затем S06 Roseltorg: same sequence per provider.
    Source-contract before capture, no unverified XHR/no paid products.
    Section-specific fixture and finite source packet only after
    zero-cost/terms check. Blocked lane сохраняет состояние, другие
    разрешённые продолжаются. S07 separate scope, no hidden crawler.
    Steps7–10: AC01/04/05/06/07/08 per admitted source; completion
    independently reportable. Не заявлять national denominator.

## Фаза D — интерфейс и practical rollout

11. AMC private consumer adapter: separate profile, strict rows,
    current/archive/review, separate clocks, positions and inventory
    status, canonical link/number, SIBUR V3 & GEH boundary, typed coverage.
    Owner-auth/no-store. Offline render actual existing evidence,
    mobile/desktop regression, no source actions/credentials through UI.
    A47 independently verifies adapter/no duplicate rows. (AC09)
12. Separate activation: exact independent code, staged runtime/rollback,
    one generation/scheduler, fresh/lag metrics. One bounded permitted
    source, verify natural result (list/detail/lot/inventory/original/
    extraction/AI/panel), zero extra spend and measured physical load.
    Uncertain lane holds; other lanes continue. Prior snapshots persist
    and unfinished tasks stay open. Normal Git/CI/approved push source/
    tests/docs, private receipts separately. Owner sees actual cards
    or clear source reason. (AC10)
13. Expand sections/periods/geography only by measured coverage/capacity
    after initial accepted source windows; avoid duplicate cells/calls.
    Scope review before enlargement. SS-002/003/009 acceptance separate
    from TA-014 launch and not automatically achieved.

## Work ownership and reuse

- TA-013 owns generic source transport/admission, metadata/document packet,
  state/coverage and versioned wire contract; TA-014 extends via explicit
  profile/catalog. Missing interface → shared change, not duplicate.
- TA-001/ARV-067 historical ontology is not approved supplier catalog.
  SS-004 and owner authority for actual competence/references.
- SIBUR/GEH keep scheduler, roots, original files, statuses and readers;
  source tests import pure functions offline, not re-fetch.
- Existing AI/DP adapters only with proven exact interface and approved
  scope, no DP write from source docs. Unknown on unavailable AI/format.
- Profile metadata staged private; no raw files in Git or public site,
  no bids, paid access or external contacts without separate decision.

Prior reusable **source** tests (not new acceptance):
`tests/test_commercial_document_acquisition.py`,
`tests/test_commercial_attachment_bytes.py`,
`tests/test_gpb_document_acquisition.py`,
`tests/test_sibur_document_acquisition.py`,
`tests/test_sibur_document_linkage.py`,
`tests/test_sibur_document_processing_batch.py`,
`tests/test_isolated_document_decoder.py`,
`tests/shared/test_document_processing.py`,
`tests/tender_research/test_document_quality_report.py`.
Check exact implementation and extend only missing contract; no live claims.


## Уточнение 31.12

Существующие этапы сохраняются; общая passive metadata, migration и
scheduler реализуются единожды по TA-013 FR-020–024/P0–P5.
Сионика участвует в проверке source authority/tenant admission, local
filter/profile and position-level quality, отдельного доступа к
restricted documents и отрицательных cross-tenant тестов. При
содержательном совпадении с Арвектумом оба профиля ссылаются на одну
доказанную публичную source identity, а не дважды собирают одну карточку.
СИБУР/ГЭХ текущие источники/история не переключаются до точного
независимого допуска; прочие источники без действующего permit остаются
UNKNOWN/NOT_ADMITTED. Фактический scope и полнота не выводятся из числа
match результатов. Запуск документов и AI только по выбранным/review
records в исходной admitted границе.
