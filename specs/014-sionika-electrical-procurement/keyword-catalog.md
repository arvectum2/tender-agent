# TA-014 — Стартовый словарь discovery (candidate, НЕ portfolio/допуск)

Источник: действующий исторический lexical screening Tender Agent
`scripts/research/commercial_watch.py:MATCHES` (TA d20258d2), Sionika Sales
`src/snapshot_screen.py:PATTERNS/CATEGORY_MAP`,
`src/qualification_worklist.py:PATTERNS` (exact SS source revision retained in owner-private evidence).
Данная таблица — текстовое представление существующих семантических
групп, не новая утверждённая конфигурация. При T02/T04 pin exact source
version, reuse compiled regex when compatible and evaluate historical
controls before activation. Не добавлять производителя в portfolio по
публичному объявлению. Матрица компетенций SS требует подтверждения владельца; OEM,
доступность, роль и product/qualification facts предоставляются компанией.

| Discovery group | Existing title/position candidate words / stems | Guard |
|---|---|---|
| Электрооборудование и распределение | электрооборуд, электротехник, распределительн…устройств, токопровод, выключател, трансформатор, ШАВР, КЭАЗ, кабель, КТП, коммутац | Бренд/расплывчатое слово не подтверждает scope или эквивалент; кабель и generic commodity по actual position. |
| Электроприводы и ЧРП | электропривод, частотн, ЧРП, электродвигател, мотор | "мотор", "частотн" в другом контексте → review. Ремонт/сервис и крышки/аксессуары отдельно. |
| КИП и метрология | КИП, КИПиА, манометр, расходомер, газоанализатор, датчик, контрольно-измерительн, метрологи, анализатор, вибропреобразоват, сенсор | Датчик/расходомер product candidate, поверка/метрологический сервис — отдельный work/service scope; расходники и запчасти review. |
| РЗА и E-SCADA | РЗА, релейн, E-SCADA, ЭСКАДА | Hardware vs software/engineering отдельно из positions. |
| АСУ ТП | АСУ ТП/АСУТП, автоматизац, контроллер, реинжиниринг, ЛСУ, шкаф…управлен, диспетчер, систем…управления производством | Внедрение/инжиниринг/СМР не чистая поставка, позиции/состав лота обязательны для подтверждения. |
| ИБП и гарантированное питание | ИБП, бесперебойн, гарантированн…питан | Сервисные договоры и монтаж отдельно; technical name не OEM approval. |
| PQ research, отдельный opt-in seed TA-001 | СТАТКОМ/STATCOM, УКРМ, конденсаторная батарея, тиристорный компенсатор/ТКРМ/SVC, фильтр гармоник/АФГ/АДФГ, качество электроэнергии | Из `data/market_intelligence/power_quality/ontology.v1.yaml`, технический контекст кВ/кВАр/cosφ/гармоники; SVG/PQ/SVC ambiguous. Не утверждённый portfolio. |
| Other historical groups, review only | СМР/ПНР/монтаж, ремонт электродвигателей, сервис приводов/компрессоров, насос/компрессор/технологическое оборудование, инженерные работы/модернизация | Не повышать в supply по одному термину; если отдельные relevant equipment position, mixed/position-review. |

Existing source categories: Электрооборудование; Системы и средства
автоматизации, метрологии и КИП; Кабельно-проводниковая продукция.
Category-only не equal exact product signal. Положительные supply cues:
"поставка", "закупка", "приобретение"; оборудование как noun/topic без этих
слов → positions required, не rejection. Stopwords/negative work
markers: строительство, СМР, капремонт, проектирование, монтаж/демонтаж,
ПНР, ремонт, обслуживание, сервис; ФР08 определяет mixed handling.
Отрицательные контексты не должны скрывать ТЗ с поставкой оборудования.

## Код, эквивалентность и provenance

ОКПД2/КТРУ если source provides, raw code+classifier version сохраняются.
В существующем утверждённом профиле Сионики нет доказанного списка кодов,
поэтому этот файл не генерирует широкую numeric prefix подборку.
Map published verified codes к подтверждённым product groups только после
T02/T04 evidence; код отсутствует => review/keyword matching. SAP/1С,
OEM internal nomenclature и коммерческий article хранить namespace and
as-published identity, не crosswalk без образца, source doc и решения.
ARV-067 `schemas/categories/electrical/` offline catalog/attributes/
relation/evidence existing; only tested subset and owner-approved
competency, no claim of approved equipment/analog. Preserve source variant,
raw technical values, units, suffixes, mandatory terms and OCR confidence.

Acceptance corpus: 14 frozen title-stage actual records (private
witness retained in owner-private evidence), per-label reviewed expected behavior, separate
synthetic counterexamples. Human review of actual positions/contracts
determines stronger supply/qualification labels. Never present historical
title-stage control as live candidate or eligible deal.
