# Tender Agent — состояние разработки на 03.12.2026

Актуализация [карты 23.11](PRODUCT_STATUS_2026-11-23.md) и [среза 30.11](PRODUCT_PROGRESS_2026-11-30.md). Это датированный слой доказательств, не новая дорожная карта, не очередь исполнения и не разрешение на эксплуатационные или внешние действия. Исторические идентификаторы, критерии и порядок APR сохранены.

## 1. Точка отсчёта

- Инженерный main: `3b2a9fbcb8e084cea0145e4bac8371376957691a`, tree `341809c75aa2193f17605ca5776287fe4d8e7d2a`. PR769 и PR770 объединены после независимого code GO; 282 целевых теста, CI каждого PR 10/10; post-merge main CI run 47158560752 SUCCESS. Старый active commit является предком main. Ветки сохранены.
- Production TA: `8e741462943c4e46c7f6fa41e949a89c9dccf737` (маркер проверен 03.12); TA/DP HTTP200, DTR не выполнялся при проверке 17:06 UTC, governor normal/10, память 72%, GPU1%. Это не аттестация нового релиза или SLO. Развёртывание 3b2a9fbc, WSF07B rebind и проверка отката ещё отдельно допускаются.
- Исполнительная очередь: последний документированный 65 DONE / 1 BLOCKED REVIEW из 66 (ARV069); это не процент готовности продукта. Очередь и единственный watchdog не изменены.
- Стадия продукта: действующий внутренний инструмент с развитым pilot foundation; инженерный код, внутренние испытания, фактический runtime и коммерческая приёмка — четыре разные границы готовности.

## 2. Одиннадцать продуктовых этапов

| Этап | Проверенный статус | Что остаётся |
|---|---|---|
| APR01 — быстрый анализ | DONE в bounded scope | Регрессии и текущая source quality |
| APR02 — 223-ФЗ | DONE только frozen corpus | Фактическая полнота текущей ЕИС, revision proof; 03.12 0/3 анализа |
| APR03 — runtime | PARTIAL, Mac mini работает; reconciliation merged | Exact release, 3 успешных scheduled cycles, 7-дневный SLO, PITR V2 последовательность, VPS/DR отдельно |
| APR03B — Workspace | DEVELOPMENT ACCEPTED | SPEC006 отчёт не получен; актуальные источники, live authenticated acceptance |
| APR04 — onboarding | PARTIAL, private bundle в main | Реальная квалификация, документы, безопасный review bundle, сверка #660 |
| APR05 — Pilot/SaaS | PARTIAL, tenant foundation и PRICE01 в main | Реальный двухклиентский staging, физический iPhone/APNs, юридические условия/поддержка; paid/public OFF |
| APR06 — коммерческая приёмка | DEVELOPMENT ONLY | Independent human/legal gold, 7 KPI, измеренная полезность |
| APR07 — качество | PARTIAL, F01–F03 code GO | Frozen LLM benchmark, текущий search/ingest SLO (weekly UNKNOWN), #500 |
| APR08 — evidence copilot | DEVELOPMENT ACCEPTED | Актуальность права, полноценная live source/semantic acceptance, production |
| APR09 — RFQ/TKP | TRIGGER-GATED | 2 оплачиваемых пилота с повторяющейся потребностью |
| APR10 — feedback/learning | TRIGGER-GATED | 30 полезных подтверждённых исправлений в 3 контекстах |

Итого: 2 bounded DONE, 7 частично готовых или development-only, 2 trigger-gated. Не экстраполировать эти категории в процент коммерческой готовности.

## 3. Spec Kit и текущие инженерные результаты

| Stage | Состояние | Доказательство и остаток |
|---|---|---|
| 003 — lifecycle | CLOSED | Существующее принятое правило stage-specific closure |
| 004 — DTR/DP | OPEN/BLOCKED | 03.12 44-ФЗ: 61 найдено, 17 дублей, 24 отсеяно, 19 manager-ready, 1 FAILED; 223-ФЗ: 8 найдено, 5 отсеяно, 0 manager-ready, 3 FAILED. Все три без документов (SOAP not_found/public parse_error). PR769/770 merged, не deployed. AC01–03 не закрыты. 1-Dec weekly evidence gap: процесс-local окна не восстанавливают 7 суток |
| 005 — PITR | OPEN | 30.11 bounded two-DB seven-day rehearsal и TA V2 5/5 — историческая evidence; актуальная natural refresh/VERIFIED и DP cutover не проверены этой сверкой. Без нового удаления |
| 006 — EIS originals | BLOCKED | Исторические пять originals, 235 verified chunks; final v2 timeout SIGKILL 1800.072s, 0 reports, независимая reconciliation pending. AC03 OPEN; retry exhausted, no replay. Resumable generation design only |
| 007 — SIBUR | DOCUMENTARY CLOSED | AC01–03 PASS в frozen documentary scope: archive48332, working30632, missing18251; 18996 observed, 15136 eligible, 8094 indexed, 6879 pending, 163 blocked, 0 unexplained; sample10 originals/140 chunks. Не production GO. #686 открыт, остатки отдельная задача |
| 008 — GEH | BLOCKED | PNG/stdin transport accepted on synthetic exact scope; OCR quality HOLD, deskew 6/7 rejected by nonregression. Preserve old inflight; separate retire/retry authority. #765 and eec71aa3 |
| 009 — internal pilot | GATED | Dependencies 004/006, real company, physical device |
| 010 — commercial quality | GATED | PRICE01 engineering merged; reviewed contracts, human quality and SLO open |
| 011 — Trading | GATED / PAPER ONLY | Verified source/availability and independent backtest |
| 012 — B2B | OPEN | Fresh 15–20 unique qualified IT leads; no legal BID_GO from historical snapshots |
| 001/002 | Existing open/in progress | Native PQ outcome/source proof and traceability, no reset |

See [stage index](../../specs/STAGES.md), [SPEC007 independent acceptance](../../specs/007-sibur-coverage/acceptance.md), [SPEC006 final timeout](../../specs/006-original-recovery/v2-final-timeout-reconciliation-20261202.json), [DTR evidence](../../specs/004-runtime-dtr-acceptance/progress-20261201.md).

## 4. Критический путь без дублирования

1. APR03/004: exact release staging and rollback/rebind/backup/resource admission, approved activation, three natural dual-profile cycles; do not replay failed items or claim current 223 support prematurely.
2. 005: verify existing TA V2 natural receipt, then DP within existing approved sequential scope. 7-day PITR evidence and retention remain separately verified.
3. 006: independent final timeout reconciliation and separately admitted resumable generation; historical plan protocol accepted, implementation/execution HOLD. No old retry. Distinct large 44-FZ RAR/PDF candidate remains local, cross-runtime acceptance and macOS memory admission outstanding.
4. SIBUR/GEH: SPEC007 documentary closure retained; no repeat snapshot. Reconcile remaining queue through existing SIBUR branch/PR527 and #686. GEH review-only residual #765 and exact OCR host successor, no automatic deskew or duplicate worker.
5. 009/010: one existing workspace, real company onboarding, two-tenant isolated workflow, device acceptance and independent commercial/quality metrics.
6. 012/001/011: narrow existing source owners, actual current evidence; no duplicated connectors, paper only. Paid pilot and external VPS separate owner decision; trigger-gated APR09/10/ARV069 unchanged.

Repository disposition: [reconciliation audit](REPOSITORY_RECONCILIATION_2026-12-03.md). Neither this status nor a PR's CI grants authority to bid, submit, sign, communicate externally, spend, deploy or write production.

Результат очистки: 5 устаревших PR закрыты без удаления веток; 9 остаточных PR и один docs PR771 остаются открыты. Сверка исходников этих девяти — отдельные незавершённые задачи, а не разрешение повторно реализовать их.
