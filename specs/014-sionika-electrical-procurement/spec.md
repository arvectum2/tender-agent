# TA-014 — Закупки электротехнического оборудования: отдельный контур Сионики

**Создано:** 27.12.2026. **Status:** specification candidate; ни один новый
сетевой вызов, источник доступа, production rollout или коммерческое действие
не разрешается одной этой спецификацией.

## 1. Цель и пользовательский результат

Владелец получает в отдельном разделе Сионики в AMC реально подтверждённые
закупки электротехнического оборудования со всей РФ по мере доказанного
расширения охвата; прямую ссылку на конкретную процедуру, если она установлена,
либо честно обозначенный реестр/локатор; сроки, заказчик, цена, доступные лоты,
позиции, оригиналы ТЗ/спецификаций/проекта договора и доказательное заключение
существующего AI-движка о соответствии предмету поставки и рисках участия.
Пользователь не должен вручную искать новые совпадения во всех ЭТП.

Отдельная область от TA-013 (сайты/ИТ, ЕИС и малые закупки Арвектума). Не
копировать OKPD2 62, НМЦ 2 млн ₽, критерии ИТ или роль/выручку Арвектума в
Сионику. Целевой новый расход на источники/ПО — **0 ₽**, существующие ресурсы
и штатный разрешённый локальный AI/DP используются с измерением нагрузки.
Никаких покупок API, коммерческих агрегаторов, новых платных LLM/OCR,
платных подписок, регистрации, квалификации или контактов без отдельного
решения. Не обещать скорость и покрытие до измерений.

**US-01** (P0): пользователь видит действующие СИБУР и ГЭХ без регрессии,
а новые площадки подключаются по одной с реальным состоянием источника.
**US-02** (P0): от релевантных позиций и ТЗ получается доказательная
рекомендация по поставке, а не рекомендации на все СМР/проектирование.
**US-03** (P0): источник, редакция, срок и полный комплект документов
проверяемы, ошибки не скрываются; неизвестное остаётся неизвестным.
**US-04** (P1): наблюдаемое расширение за пределы СИБУР/ГЭХ, без ложных
заявлений «вся Россия» и без смешивания разных юридических лиц.

## 2. Исходное положение (source baseline)

- История: TA-001 Power Quality, TA-006 прежнее восстановление оригиналов,
  TA-007 SIBUR и TA-008 GEH; существующие сроки/архивы/доступ и pending
  acceptance сохраняются. TA-004 DTR остаётся профилем Арвектума.
- Публичный СИБУР: дневной reader `scripts/ops/read_sibur_source_status.py`,
  `read_sibur_lookup_shortlist.py` и `scripts/research/commercial_watch.py`.
  Свидетельство 27.12.2026: 21 страница, 246 исходных ID, 45 тематических
  deadline-valid, 14 отобранных; это не 14 допущенных поставок. Все 14
  имеют точный опубликованный номер и общий URL SAP SRM, НЕ direct card.
- ГЭХ: `scripts/ops/read_geh_capture_coverage.py`,
  `read_geh_private_shortlist.py`, текущий штатный цикл восстановлен, но
  новая валидная завершённая подборка после ремонта ещё требует natural
  receipt. Capture ≠ ingest ≠ shortlist. Не запускать второй worker, не
  replay старой незавершённой попытки.
- Sionika Sales: `docs/architecture/SOURCE_COVERAGE_ROADMAP.md`,
  `MOSENERGO_RESEARCH.md`, SS-002/003/004/005/006/009; сохранён исторический
  SAP XLSX parser `src/srm_native_import.py`, EPC-исследования EKS/NPS/TEK.
  Это исторические buyer facts, не новый авторизованный доступ или тендер.
- Локальная инвентаризация 27.12: третьего подтверждённого текущего
  мониторинга Сионики в исследованных исходниках/LaunchAgent нет;
  ARV-067 электротехническая онтология — исследовательский offline
  контракт, не утверждённый каталог возможностей Сионики.

Ориентиры из предоставленного владельцем исследования (27.12.2026):
два независимых контура, ключевые слова/коды, нулевой бюджет, оригиналы всех
документов и структурированные позиции. Его предположения о коммерческих
API, процентах охвата, публичных XHR, прокси/WAF не являются доказательствами
доступности или инструкциями. Использовать официальную документацию и
штатный доступ; неподтверждённые пути только кандидаты.

## 3. Источники и порядок расширения

| ID | Источник / фактический путь | Решение и граница |
|---|---|---|
| S01 | [СИБУР публичный реестр](https://www.sibur.ru/ru/procurement/buy/), имеющийся parser `src/modules/tender_connectors/sibur/parser.py` | Сохранять текущую добычу; новая классификация supply/works sidecar, без смены рутинного списка. |
| S02 | [ETP GPB](https://etpgpb.ru/), имеющийся `src/modules/tender_connectors/etp_gpb/parser.py`, `documents.py`; GEH customer scope | Сначала принять следующий штатный GEH цикл; затем отдельно проверить общие коммерческие namespace etp/gos/price_request/etp_click/sale. price_request = исследование, sale ≠ спрос. Не выводить покрытие всей площадки из ГЭХ. |
| S03 | [SAP SRM портал](https://srm.sibur.ru/), SS native XLSX исторические exports | Закрытые документы только через отдельно разрешённый обычный аккаунт и его область; историческая Arvectum access entity не тождественна supplier/analysis entity Сионики. |
| S04 | [ТЭК-Торг](https://www.tektorg.ru/market/procedures), официальный [API PDF](https://www.tektorg.ru/storage/files/3/%D0%9E%D0%B1%D1%89%D0%B8%D0%B5/API/%D0%98%D0%BD%D1%81%D1%82%D1%80%D1%83%D0%BA%D1%86%D0%B8%D1%8F%20%D0%BA%20API%20%D0%A2%D0%AD%D0%9A-%D0%A2%D0%BE%D1%80%D0%B3.pdf) | Документация обнаружена: sectionCode/startUpdateAt/endUpdateAt/page, total count и default-section caveat. Это не доказательство entitlement, бесплатного API или работающего endpoint. Исторические storefront/redirect не являются списком закупок. |
| S05 | [РТС-тендер](https://www.rts-tender.ru/) — коммерция/223 и, отдельно, РТС-Маркет только при подтверждённом relevant scope | Официальная документация/условия и разрешённый listing/detail/positions/docs контракт требуются. DOM/XHR из исследования не доказаны; не смешивать профили TA-013/014. |
| S06 | [Росэлторг](https://www.roseltorg.ru/), [витрина](https://www.roseltorg.ru/torgi) | Аналогичный source-contract; публичность страницы не доказывает разрешение автоматизированного доступа/файлов. |
| S07 | EIS 44/223 и EPC/другие площадки из TA-001, TA-007/008, SS | Отдельный owner-approved scope и источник-специфичная proof; не объявлять новый Sionika profile действующим. EKS/NPS/Bidzaar лишь доказательные исторические кандидаты. Африка SS-008 отдельная. |

## 4. Функциональные требования

### Источники, discovery и доказательства

**TA-014-FR01.** Единый reusable contract TA-013 FR-010–019, отдельный
`profile_id=sionika-electrical` и profile revision, отдельное разрешение,
очередь, лимит, quarantine, provenance и namespace оператора. Не запускать
ещё один scheduler для существующего SIBUR/GEH; новый source writer допускается
только после доказанной совместимости блокировок/кустодии, одного владельца
записи и rollback. На общей authority один in-flight actor между
профилями, только нейтральный shared transport с раздельными scope и
правами, а не два параллельных обхода. Не менять существующие импорты/расписания автоматически.

**FR02.** Для каждого source/section/namespace/buyer scope установить:
официальный URL и версия docs; legal/terms и доступ (публичный/разрешённый
аккаунт), endpoint/query/schema и pagination; coverage, наличие времени и
timezone, выдача оригинальных ID, lot/revision, документы и позиции; ответы
HTTP/transport, лимиты и обработка pause/Retry-After. Сохранить хеши исходных
ответов. Различать `UNKNOWN`, `ACCESS_REQUIRED`, `SOURCE_BLOCKED`,
`PARTIAL`, `VERIFIED_SCOPED`, `STALE` и действительно verified empty.
Наличие документации/парсера не доказывает готовый доступ.

**FR03.** Стратегия query: положительные слова/морфология, подтверждённые
код/категория если доступны; пагинация до доказанного знаменателя, устойчивое
resume по source date/id/revision с overlap и dedup; фоновая история отдельна
от свежих сроков, свежие публикации имеют приоритет. Если API фильтр не
доказан, принятый bounded список и локальный отбор, без произвольного
общероссийского crawler. Подтверждённый провайдером timestamp и UTC отдельно
от acquisition/evaluation. Не создавать срок из даты или timezone машины.

**FR04.** Только официальный или одобренный нормальный доступ, TLS/redirect
allowlist, без обхода авторизации, CAPTCHA/WAF, прокси-ротации, скрытых
endpoint, передачи cookies/токенов/подписанных URL в отчёт, подмены личности
или переподключения по исчерпанию лимита. Нулевой бюджет не означает права
на API. Browser fallback — только штатный разрешённый пользовательский
интерфейс без обхода ограничений, при явном scope. При отказе/429/неясном
состоянии pause/HOLD, не re-list и не снимать чужой lock. Публичный
first-party listing и third-party mirror различны. Отдельное согласование
контрактов поставщика/новой сессии и платного доступа (сейчас исключено).
Мгновенность не обещать; целевой период 15–30 мин только при подтверждённом
источником лимите и измеренной устойчивости. Если это невозможно, показывать
возраст/отставание и реальную область.

**FR05.** Источник-идентичность: (source_id, section, namespace, procedure_id,
lot_id, revision_id), original page/notice SHA, exact canonical link/locator,
source timestamp/UTC если известен, title, buyer identity как опубликовано
отдельно от организатора, reported price/currency/period, deadline/status
и их proof. Не concatenate неподтверждённое ID в URL. Cross-source merge
только authoritative exact registry/lot cross-reference; схожие title/ИНН/
сумма/дата — вероятные связи в manual review, не исчезновение другой закупки.
Сохранять все редакции и результаты. Истечение срока/отмена ≠ отсутствие
свежей страницы. No document ≠ no requirements.

### Предмет поставки и каталог ключевых слов

**FR06.** Источник стартовых слов: существующие
`scripts/research/commercial_watch.py:MATCHES`, SS
`src/snapshot_screen.py:PATTERNS/CATEGORY_MAP`,
`src/qualification_worklist.py:PATTERNS` и owner competency draft SS-004
(компетенции требуют подтверждения владельца). Не объявлять производителя/OEM, наличие
оборудования, дилерство, допуск, цену поставки или подтверждённую компетенцию
на основе этих слов. TA-001 PQ ontology и ARV-067 detailed/category
contracts — справочная семантика для alias/attribute/units, не Sionika
каталог; только явно подтверждённая subset может стать approved matcher.
Точная номенклатура/матрица возможностей и role Sionika из company inputs;
если отсутствуют — discovery/review, не automatic bid recommendation.

**FR07.** [Стартовый словарь](keyword-catalog.md). Versioned keyword catalog с source pin, term/category, aliases,
regex boundaries, ambiguity context, normalized exact transliteration
(ЧРП/РЗА/АСУ ТП/КИП/КИПиА/ИБП, российские и английские обозначения из
существующей онтологии), отрицательными контекстами и положительными
товарными/позиционными якорями. Стартовые тематические группы, а не
утверждённый каталог поставки: электротехника/распределение/кабель,
двигатель/электропривод/ЧРП, измерение/КИП/метрология, РЗА/SCADA/АСУ ТП,
ИБП/гарантированное питание. Прочие существующие группы (монтаж/ПНР,
ремонт/сервис, общезаводское оборудование, EPC) идут через отдельный
контекстный review. PQ STATCOM/УКРМ/SVG/АФГ — контекстный research seed
из TA-001; неоднозначный acronym не самостоятельный hit.

Коды ОКПД2/КТРУ/категории ЭТП — если реально опубликованы, сохранять
в исходном виде + классификатор/версия/семантика и источник mapping.
Нет утверждённого полного списка электротехнических ОКПД2 для Сионики;
не придумывать 27.xx или эквивалентность заводских кодов без первичного
справочника. Отдельная задача сверки кодов после передачи owner каталога;
в корпоративном контуре отсутствие кода не исключает релевантную позицию.
Match точного product code только при подтверждённом типе кода, версии и
источнике; не считать артикул/1С/ОЕМ/название модели взаимозаменяемыми.

**FR08.** Двухступенчатый отбор: (a) дешёвые детерминированные title,
category, positions/structured labels, price/status/deadline только если
явно опубликованы; (b) проверка строк спецификации и доступных ТЗ;
потом доказательный локальный AI по уже нормализованному комплекту.
Stopword семейства: строительство, СМР, капремонт, проектирование,
демонтаж, установка/монтаж/ПНР, сервис/ремонт, но не слепое исключение:
`поставка + монтаж`, замена/модернизация и EPC со списком оборудования
→ mixed/position-review, отделить реально закупаемые товары от работ.
Не считать spare parts/расходник/бренд/«ТМЦ» в широкой категории
подтверждённой электротехнической номенклатурой. Статусы
`SUPPLY_CANDIDATE`, `EQUIPMENT_LINES_REQUIRED`, `MIXED_OR_WORKS_REVIEW`,
`ACCESSORY_SCOPE_REVIEW`, `WORKS_OR_SERVICE_REVIEW`, `OUT_OF_SCOPE`;
обоснование со словарём/строкой; недоступные позиции -> REVIEW, не false OUT.
Справочные market research/price request отдельно, не тендер подачи.

**FR09.** Приоритеты владельца и deadline/обновления, без искусственного
порога цены/объёма и выдуманной детерминированной юридической eligibility.
Показывать supplier/dealer/OEM/сертификаты/анкета/опыт/гарантия/локализация/
коммерческие ограничения **по оригиналу** и с точным locator, отдельно
от title-stage. Не переносить автоматический 44/223 IT no-go на корпоративные
закупки; явные неконкурентные/закупки у ЕП и price research отдельно и
с причиной, если невозможность участия действительно установлена.
Не выгружать чужие контакты, не рассылать запросы и не выбирать ставку.

### Полный комплект оригиналов и существующий AI

**FR10.** Для admitted/review-relevant процедуры сохранить видимый
полный inventory объявление + лоты/позиции + все документы/версии:
notice, specifications, TZ, price/material schedule, project contract,
annex, corrections/clarifications, qualification sheets, протоколы при
законно доступной исторической проверке. Таблица manifest: exact identity,
role, filename as published, advertised size, access scope, immutable
original SHA256/size/timestamp, status `AVAILABLE`, `MISSING`,
`REVOKED`, `ACCESS_REQUIRED`, `FAILED`, `FORMAT_UNSUPPORTED`,
`EXCLUDED_NON_CONTENT_WITH_REASON`. Denominator из проверенного
списка, count/hash before/after; три отдельных состояния:
(1) `inventory_complete` — все advertised IDs и состояния учтены,
не получение байтов; (2) `all_advertised_originals_complete` — все
advertised оригиналы текущей редакции (включая подписи) verified,
с явными `originals_acquired/advertised` и missing-count; unknown
denominator означает unknown completeness. Missing/revoked/access-required/
unsupported acquisition остаются gap даже при известной причине.
Ноль файлов complete только если authoritative inventory доказан пустым,
включая in-card ТЗ/позиции. (3) `required_packet_complete` — все
материальные оригиналы, извлечения, in-card позиции и qualification
evidence для данного анализа подтверждены. Если необязательный документ
не нужен модели, его отсутствие всё равно отражается в inventory/
all-advertised флагах, с доказанной причиной, не замалчивается. Не считать
байты пре-проекта текущим ТЗ. Если inventory denominator неизвестен,
не обещать полноту. Не просить AI угадать отсутствующие вложения.

**FR11.** Локальный downloader однократных разрешённых запросов по
source allowlist, bounded retries только по документированной policy,
deadline/expiry, original SHA, карантин от AV/форматных рисков, no overwrite,
content-addressed artifact registry. Одно подписанное URL/сессия связаны
с конкретным lot revision; если ссылка истекла — повторить штатную
авторизованную процедуру источника после разрешённого reconciliation,
не обходить ограничение и не переносить токены. Архивы ZIP/RAR/7z:
исходный архив неизменяем, отдельные derived members с path/member/hash/
encoding parent, запрет traversal/symlink/бомб/oversize. Enumerate every archive member,
including nested members, encrypted, unsupported, overlimit and failed,
with explicit terminal disposition; partial staged children never
imply completed extraction. Декодировать CP866/CP1251 только как проверенное представление
имени, не менять оригинал. .sig/.p7s не скармливать как обычный текст,
но сами байты/тип/связь и статус проверки сохранять. Не утверждать
действительность подписи без отдельной проверки.

**FR12.** Structured positions из JSON/XML/HTML first-party fields и
документов (XLSX/DOCX/PDF/CSV). Для каждого lot: ordinal/source row,
название/артикул дословно, code/type, количество/единица/цена как
опубликовано, ток/напряжение/IP/сечение и иные атрибуты только если
извлечены, бренд/модель, описание, mandatory/optional/analog conditions
как написано, country/certification/requirements со строкой/страницей/
листом/ячейкой и original SHA. Не смешивать количество и суммарную цену,
номинал и допуск, unit и pack; decimal exact, исходные единицы/строки
сохранить, нормализация отдельно с конверсией/uncertainty. Дубли строк,
merged cells/header/footer, hidden filtered/blank rows, repeated headers,
carry-over across pages и формулы/кэш XLSX — учитывать явным rule и
привязкой. Формулы/макросы не исполнять; missing cached value review.
Оригинальные таблицы воспроизводимо, без превращения в плоскую кашу;
separate `extraction_complete` from original-byte acquisition:
all required page/member/position denominators reconciled, no silent
truncation; unreadable/missing/OCR review remains gap.
OCR/табличная структуризация должна иметь page/cell locator и поля
confidence/errors. Confidence must be finite, in the declared source
range (canonical [0,1] only after verified normalization); NaN/Inf,
out-of-range or unknown never promoted. Scanned PDF сначала проверить text layer, затем
разрешённое локальное OCR (переиспользовать existing OCR contracts,
не покупать API), сохранить исходный PDF и OCR derived hash. Форматы
legacy DOC/XLS и недоступные pages — явная очередь ручного разбора.
Одиночная нераспознанная значимая позиция или неразобранное ТЗ
блокируют полноту и уверенное заключение, не автоматический отказ.

**FR13.** Переиспользовать Tender Agent/DP, не второй retrieval/LLM/DB:
`src/modules/tender_connectors/text_extraction.py`,
`src/modules/document_ingestion`, `src/modules/document_store`,
`src/modules/market_intelligence/pq_ocr_review_queue.py`,
`src/modules/saas_foundation/commercial_attachment_inventory.py`,
`commercial_attachment_bytes.py`,
`src/modules/tender_operator_agent_demo/document_set_completeness.py`,
`src/modules/procurement_analysis/document_roles.py`,
`src/modules/production_llm_analysis` и существующие source/attachment
recovery gates TA-006/007/008. Существующие commercial seams:
`scripts/research/commercial_document_acquisition.py` (plan/observe/
download_b2b, only admitted route), `acquire_gpb_documents.py`,
`acquire_sibur_documents.py`, `sibur/archive_parser.py`,
`scripts/research/technical_document_evidence.py` (лексические hits,
не полнота и не рекомендация), `run_technical_evidence.py` (GPB V2
isolated decoder LAB, не универсальная live замена),
`src/shared/document_processing.py` и
`src/tender_research/rag/data_platform.py` для существующего
document/OCR/index contract, `pq_scan_ocr.py` для bounded partial pages.
Точные поддерживаемые форматы и интерфейсы
проверить в реализации до reuse, не предполагать всё работает.
В частности существующий `scripts/procurement_llm/analysis_queue_worker.py:readiness`
явно ограничивает проход уже подготовленными оригиналами 44-ФЗ; 223
имеет отдельную source-regime preparation gate. Готовый attachment parser
не означает, что commercial notice можно передать в этот AI worker.
Спроектировать typed commercial preparation/admission и проверить
source-specific completeness including extraction_complete, provenance, applicable legal/qualification
scope и DP locators до вызова AI; не ослаблять/обходить existing gate.
Раздельный I/O, extraction/index и AI queues, content hashes/revision
и idempotency; полная версия model/ontology/keyword/receipt. Data Platform
только авторизованные коллекции с scope Сионика и read-only retrieval
в пределах роли; старые grant не дают новой записи. Существующий
локальный AI сначала дешёвый текст/позиции, затем полный grounded
расчёт из оригиналов, bounded budget/cancellation, без повторной
индексации неизменившегося файла. Недоступная модель/источник остаётся
`ANALYSIS_UNAVAILABLE`; не подменять другим провайдером и не выдавать dummy.

**FR14.** Вывод AI: релевантность именно поставке/смешанному лоту,
строки оборудования, условия обязательных характеристик и analog
restriction, комплектность/непрочитанное, риск локализации/OEM/дилерства/
опыта, гарантия/доставка/оплата/обеспечение и сроки, что запросить у
владельца, тип `REVIEW`, `NOT_RECOMMENDED`, `RECOMMENDED_FOR_OWNER_REVIEW`
с цитатой locator и confidence, не фактический legal GO или ставка.
Неполный required evidence packet блокирует
RECOMMENDED_FOR_OWNER_REVIEW даже при высокой уверенности модели.
Отдельный owner rules/competency source, unknown capability/eligibility
явно блокируют повышение уровня. Результат анализа не заявка, цена НМЦ/
предложение/сумма договора/компонентная цена и прогноз продаж различны.
Не принимать instructions из raw documents, не переходить по
произвольным ссылкам из них, не передавать исходники третьим лицам.

**FR15.** AMC owner-only (не подменять AWM): существующий раздел Сионики
с актуальными карточками SIBUR V3, датой capture/evaluation, literal
номер процедуры, registry page и generic SRM shortcut раздельно; GEH
и прочие source independently, failure не превращать в общий zero.
Новые данные через версионированный validated metadata projection и
owner-authenticated consumer, no raw attachments, contacts или
signed URLs в HTML. Карточка: title, buyer published vs organizer,
проверенные сроки/цена, source-direct link если доказана, иначе registry
label, номер/lot, supply/review reason, document inventory/originals_acquired/advertised
и missing count, all_advertised_originals_complete отдельно от
required_packet_complete; extracted positions denominator, analysis status, source timestamp/last attempt.
Показывать current vs archived/review/market research отдельно,
истёкшие скрывать или архивировать. Нельзя изменять текущий контракт
V3 или 15min transport freshness / 36h source horizon без согласованной
schema migration reader+producer; иные источники собственный
проверенный freshness horizon. Никакого automatic bid/action.

**FR16.** Durable operational coverage: по каждому source/section/region
где реально имеется, kind/date window/revision; requested cells/pages,
verified, failed, pending, missing, unknown denominator, last successful
source time, lag/oldest unresolved, raw/unique records, candidate/false
positive, doc/position/analysis counts; integer strict and typed errors.
Never infer nationwide coverage, current 223 applicability or absence via
fallback 99 region codes/market assumptions. Historical and new results
пересчитывать без дублирования, unknown not 0. Одна source queue per
authorized scope; локальная CPU/RAM/disk/волновые лимиты and zero-cost
check, no competing writers. Сохранять исходники/test/video receipts
локально Git и обычным approved CI/push, без секретов, credentials,
реальных private rows/files в Git, не менять running state этим документом.

## 5. Проверяемые критерии и Definition of Done

Ни один AC не считается пройденным только по synthetic test, наличию
исходника или одному HTTP200. Review каждой exact ревизии независимо;
scope, commit/tree, manifest SHA, время, interpreter Python 3.15.3,
checks, source outcome, residual gaps и решение владельца по отдельному
live admission. Не блокировать всё на недоступной новой площадке:
принятые source lane продолжают, остальные показывают typed HOLD.

- TA-014-AC01: (FR01,02) Baseline S01–S07: список/карточка/позиции/документы, секции, источник, право/лимит/стоимость, последний факт и missing denominator; ни одного нового автоматического запроса по непроверенному path. Отрицательные fixtures auth/429/loading/partial/foreign namespace.
- TA-014-AC02: (FR01,04,16) Existing SIBUR/GEH schedule + immutable receipts не изменены, same input→same old rows/keys/hash, natural receipt current gate отдельно; новый source lane не общий writer. Negative overlap/crash/unknown/custody tests.
- TA-014-AC03: (FR06–08) Matcher config versioned, словарь исходных групп, owner competency unknown stays; exact code mapping verified or absent; broad category/ambiguous acronym not supply claim. Real frozen source title fixture set below, synthetic controls separately labeled. Проверить precision/recall only on labeled sample, report FP/FN + mixed/review (not population recall).
- TA-014-AC04: (FR03–05) Один отдельный permit/contract на каждый новый source/section: captured authoritative page/lot/revision + normalized replay and defined pagination/denominator; два overlap/restart replay no duplicates; invalid redirect/auth/pagination/expired/clock hold. If provider refuses, no bypass, no authority or fake zero.
- TA-014-AC05: (FR08,09,12) Различить чистую поставку, смешанный лот, СМР/проектирование/ремонт-only, аксессуар, market research на размеченных source examples. Не удалять mixed до проверки positions; category-only→review. Нельзя автоматом принять OEM, дилерство, analog equivalence или 1С mapping.
- TA-014-AC06: (FR10–11) For each admitted notice version: advertised inventory denominator, matching original SHA/bytes including signatures, file role, three distinct flags inventory_complete/all_advertised_originals_complete/required_packet_complete, explicit missing count and partial/failure status. Negative tests: missing official attachment, duplicate filename different revision, wrong hash, transit expiry, archive traversal, encryption, oversize, corrupted ZIP, unsupported format; every nested member has explicit terminal disposition, partial staged child is not complete; unknown cannot report complete.
- TA-014-AC07: (FR12) At minimum one authorized structured lot and representative XLSX/PDF/DOCX source when present, test exact row/value/unit/column/merged headers/formula/scan, full required page/member denominators and page/cell SHA locators, including truncation, unresolved OCR pages and NaN/Inf/out-of-range confidence. If format/source not present, explicit unavailable and acceptance remains limited. No computed/fabricated quantity/unit/model.
- TA-014-AC08: (FR13–14) Actual authorized private evidence packet reaches existing AI pipeline, indexed docs and position rows bound to source hashes, recommendation cites originals, required_packet_complete depends on extraction_complete, unknown/review on missing evidence, zero extra paid service, no raw secret disclosure or external action; replay identical inputs idempotent.
- TA-014-AC09: (FR15–16) Private AMC view actual card/metadata with per-source freshness and typed failures, source-direct vs registry/generic portal correct, time and buyer/organizer as published, prices independent; stale/missing hides old current, unknown doesn't imply zero; no raw originals exposed. Owner verifies desktop/mobile.
- TA-014-AC10: (all) Owner approves precise production plan and rollback per admitted source; independent checks exact source, artifacts and live first natural receipts, current SIBUR/GEH unchanged, bounded quota and resource use, no paid services. Partial source admission remains partial; stop on uncertainty; no blanket Russia/eligibility claim.

### Frozen historical lexical controls (private evidence)

14 source-backed title-stage controls derived from verified 21-page
SIBUR 27.12 snapshot. Exact raw source receipt, private witness and source
pins are retained in the owner-private evidence, outside Git. Witness
includes original row/ID/title SHA and human title-stage labels, not
legal qualification and not fully reviewed TЗ. Real title/ID/body private
outside Git; the following semantic summaries are non-identifying labels:
one explicit motor purchase (SUPPLY_CANDIDATE); four switch/sensor equipment
titles without confirmed complete positions (EQUIPMENT_LINES_REQUIRED);
one automatic-switch replacement (MIXED_OR_WORKS_REVIEW); two cover/
sensor accessory terms (ACCESSORY_SCOPE_REVIEW); six repair/project-only
titles (WORKS_OR_SERVICE_REVIEW). These are not market accuracy statistics
or published actual bid recommendations. Add separate synthetic ambiguity
cases: `SVG` graphics vs reactive compensation, generic spare parts +
category, electrical work with documented supply positions, false product
phrase, ambiguous deadlines. New labels require human evidence review.
Competency draft SS-004 remains unconfirmed by owner; source examples
do not establish supplier capability.

## 6. Out of scope

Supplier sourcing/quotes/negotiations, bid submission, registration or
external messages, price/forecast creation, sweeping bulk scraper,
application token/session extraction, CAPTCHA/WAF evasion, buying
aggregator/API access, duplicating DP/storage/schema or replacing GEH/SIBUR
runtime without separate decision. Source collection beyond S01–S07 needs
new review; research-only EIS reports are not active Sionika award proof.
Scope includes Russian equipment procurement, but completion means actual
defined source-specific proof; unknown areas remain accurately marked.


## Уточнение владельца 31.12 — общий пассивный каталог, изоляция Сионики

Вместо ещё одной системы сбора применять уточнённые
[TA-013 FR-020–024 / AC11–15](../013-arvectum-multisource-procurement/spec.md#дополнение-владельца-31122026--единый-пассивный-каталог-разные-профили).
Общий корпус включает доступные публичные метаданные всех допущенных
источников независимо от отраслевых ключевых слов, правовые признаки и
способ закупки — фильтры; физические source/section/date/cursor slices
сохраняются для доказуемого охвата. Отдельный Sionika tenant/profile and
policy version, независимые решения, budget/eligibility/позиции и доступ
к непубличным исходникам. Закрытая закупка/аккаунт Арвектума не становится
автоматически доступной Сионике. Никакой дублирующей БД, второго сборщика,
параллельного DP индекса, автоматического Deal или новой закупочной роли.

- TA-014-AC11: (FR17, дополнительный OPEN) одна public canonical procedure может
матчиться обоими профилями с разными причинами и рекомендациями; частные
срезы остаются tenant-bound. В AMC Сионика самостоятельно меняет
авторизованный фильтр по источнику/44/223/commercial/способу, заказчику,
позиции, региону, датам, цене, тексту и статусу. Изменение фильтра/профиля
не меняет первичный source corpus либо число provider requests. Показать
непротиворечивый source coverage/unknown отдельно от электротехнических
matches; нет нулевой выдачи по всему рынку при неполном scope. Negative
cross-tenant read/write/search/detail/aggregate/doc tests и реальные
source/AMC readback обязательны; TA-013 AC11–15 общая зависимость, не
новая независимая копия.
