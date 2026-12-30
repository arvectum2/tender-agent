# Матрица 19 критериев

| ID | Пакет | Достаточное свидетельство | Связь | Baseline |
|---|---|---|---|---|
| AC-01 | A1 | Manifest всех подтверждённых доступных регионов и реальное measured covered/expected по региону | Spec013 T08–T11 | PARTIAL |
| AC-02 | A1 | Два естественных receipt 44/223; реестр допусков и ограничения дополнительных источников | Spec013 T02–T03,T07,T12–T17 | PARTIAL |
| AC-03 | A1 | Actual incremental slots/checkpoints с recovery конкретного пропуска и freshness, ≤час если технически возможно | Spec013 T04,T07,T11,T22,T25 | HOLD |
| AC-04 | A1 | Версия профиля и реальные IN/OUT/REVIEW с объяснением, manual search, negative tenant isolation | Spec013 T06,T10,T20 | PARTIAL |
| AC-05 | A2 | Notice/edition/SHA, declared/saved/parsed раздельно, explicit missing, реальные 44/223 и cache replay | Spec013 T18–T19 | PARTIAL |
| AC-06 | A3 | Все применимые позиции каталога рассмотрены, фактические runs с привязкой каждого поля | Spec015 T01–T05; Spec016 T07–08 | PARTIAL |
| AC-07 | A3 | Критические требования/деньги/сроки проверены по точным абзацам/ячейкам оригиналов соответствующей редакции | Spec015 T03,T05; Spec016 T07,T12 | HOLD |
| AC-08 | A3 | Раздельные машиночитаемые причины неизвестного и правила показа, обратная совместимость и контрпримеры | Spec015 T02–T04; Spec016 T07–08 | OPEN |
| AC-09 | A4 | Автоматическая штатная запись с квитанцией и фактическое чтение той же карточки/ревизии в ARC и AMC | Spec016 T03–T06,T13–T14 | PARTIAL |
| AC-10 | A4 | Повтор/конкуренция/изменённый payload не дублируют карточку или утверждение, revision conflict явно | Spec013 T05; Spec016 T03–T04,T13 | PARTIAL |
| AC-11 | A2/A3 | Реальная новая редакция и новый анализ только затронутых данных; прежние sources и override сохраняются | Spec013 T05,T10,T18; Spec015 T03 | OPEN |
| AC-12 | A4 | Lifecycle по фактам с источником на переход, owner override/ambiguous review, подтверждённые старые несоответствия исправлены | Spec016 T03–T04,T10 | HOLD |
| AC-13 | A4 | Естественная команда обычного ChatGPT → типизированный ARC → readback; ambiguity/unsupported и рынок/реестр отдельно | Spec016 T05–T06,T11,T13–T14 | PARTIAL |
| AC-14 | A1–A4 | Контролируемый отказ каждой стадии, resume без дубликата/потери, no blind retry/fake success | Spec013 T04,T19,T25; Spec016 T04 | OPEN |
| AC-15 | A5 | Browser/ARC coverage, свежесть, errors, active/pending queues и limits сопоставлены, пробелы не green | Spec013 T22–T23; AMC | PARTIAL |
| AC-16 | A5 | Один естественный выпуск в действующем канале с реальными событиями, явными gaps и квитанцией доставки | AMC existing digest | OPEN |
| AC-17 | A6 | Реальный census, целево ≥20; разные законы/регионы/типы, IN/OUT, доказанные стадийные receipts, no filler | plan.md | HOLD |
| AC-18 | A6 | 72ч неизменного production candidate, естественные слоты, lag/coverage/ошибки/возобновление | plan.md; Spec013 T25 | NOT STARTED |
| AC-19 | Независимый reviewer | Точный approved skill, свежий независимый review, verified report + manifest, критерии/ограничения | plan.md | NOT STARTED |

PARTIAL — частичное свидетельство; OPEN — завершение не подтверждено;
HOLD — установленный блокер. Ни один из этих статусов не PASS.
