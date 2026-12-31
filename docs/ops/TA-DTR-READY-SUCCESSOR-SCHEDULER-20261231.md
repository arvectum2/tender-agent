# R4 successor scheduler source — not activated

`ready_successor_scheduler` is a distinct native scheduler consumer of the
independently accepted inert registration draft
`9f3b698806ede8fdffa58b2c1b3334b88951d1c47f7e677fc616e40a333948ca`.
The old R3 runtime, HOLD, policy, journal, queue and scope are not changed.
No R3 admission can authorize R4. The runtime gate checks a separate
external source-seal manifest, independent GO, actual owner authorization
with exact distinct message/reply identity, and native registration bound
to the new home inode and old/new queue roots. No such actual authorization
or registration is generated here.

The new private journal retains five consumed ticks on 31 Dec UTC and
30-minute cadence from the exact last R3 tick. No new claim if cap48 already
used; Jan 1 UTC restarts the daily count (same cutoff, 2 Jan 00:00 UTC). Each
new intent and its parent journal are durably synced before the existing `queue_runner.tick` strict-first
finite-group worker, with cap2 archive GETs and existing 16 archive ceiling,
fixed plan/no generation refresh/no recovery. The guard rechecks current
admission and exact current rows/ledger under the worker's own queue lock.
No relist of any of the already started five cells; at most the eleven
initially missing cells can receive a first listing. No loss or unrelated
change of any started-cell ledger; verified cells cannot be selected.
After the worker and report, exact old/source/authority/claim checks run again; drift holds rather than publishing success. A failed/unknown/incomplete consumed tick holds; never replay it. The
separate R4 journal and terminal reports do not overwrite R3 or its AMC
pointer. Reporting reuses existing history and screened export, no DB write.

Source-only dry command: `python3.15 -B scripts/dry_run_dtr_ready_successor.py
--dry-registration --preview <exact private draft> --old-home <old home>
--old-queue <old queue> --proposal <exact proposal> --stage <accepted stage>
--future-home <absent R4 home>`. It validates current stage against the pin,
returns only bounded status/coverage/budget; no registration/activation.
No collecting CLI is added. Future native launch invokes `scheduler_tick`
only with externally admitted exact pins in the sealed source package.

CP3.15.3 synthetic only: 34/34 normal and -O across requalification, staged successor,
registration and scheduler suites; nine scheduler tests. Synthetic dispatcher checks prior5→new6, next day→1, cutoff,
cap48 before any claim, 30min cadence, strict-first/cap2/no relist guard,
actual pin/legacy rejection, unchanged old roots, and no replay after
uncertain consumed claim. R2 verifies fsync order, parent-fsync failure
blocks dispatch and late old HOLD drift prevents success even after report. Ruff clean. No actual provider or registration.

Remaining before activation: independent exact source/worker guard review;
package source as sealed immutable manifest (distinct R4 schema), validate
physical encrypted SSD and exact roots again, construct separately admitted
native registration and natural schedule, independently qualify worker and
rollback, then owner approval of that exact package. Never reuse the old R3
scheduler or change old HOLD. AMC R4 read-side promotion remains separate:
no new current market claim until actual observed results and verified readback.
