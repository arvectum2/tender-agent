# TA-AMC-END-TO-END-01 · DTR readback sidecar rebind candidate

30 December 2026. Restore the read-only status transport, not the
provider collector. No provider call, PostgreSQL mutation, schema
change, production file replacement, launchctl action or main/push.

## Verified cause

The enabled DTR status sidecar exits 2 and writes UNAVAILABLE. Its
installed source matches the exact retained manifest. It requires
Tender Agent 8e741462943c4e46c7f6fa41e949a89c9dccf737 while the dated
backend-active marker and clean release source resolve to
41d24ddf0be6b1636243b013193eb7e5ed05d270. This fails the old runtime
pin before connection. The old runner also expects schema 128;
the selected current release and positive guarded smoke bind
133_owner_coverage_stream. These are independent of the old daily
DTR runner's errors and the SOAP shadow's active source HOLD.

## Native staged candidate and exact evidence

One native launch label, retained 300s cadence, no RunAtLoad/KeepAlive.
Only interpreter ProgramArguments[0] changes structurally in the
plist. The reader and receipt schema/source are unchanged. The
rebound runner verifies the current marker/release/source/venv,
same daily/backend DB target and expected role, exact schema and
primary, then asserts transaction_read_only=on inside the existing
REPEATABLE READ READ ONLY transaction. It rejects a changed backend
marker/maintenance interlock after reading and leaves UNAVAILABLE,
not a fallback snapshot. No secrets written in receipts.

- Sidecar runner: 4cbd1154db8622877844d90926f8aaa8fd9f8ed3edfecfb720d807fabf27469e
- Unchanged dual reader: 50b7fc8205ec01478b37cc55d664b47ad3d8a897d4c8372ffd92c23213ae6da9
- Candidate plist: 735a67f66682239ce7b54a0009e75b97cbc913b9ac04b11eb788742e08769f35
- External SSD private package manifest: 7a97d30f7288d6f585734f31cc88b1d4f8ae69abdfed8b2f2733272aa99a8b13
- Real staged receipt: db2d215e868605c6af918bb59baaf82a82f06ee7c6066fc3d982ea798c35dc56
- Synthetic release/schema boundary proof: 035c5c8815f331371a967d245b70cc86367200db014a63b8bb632af0fded6b50

Python 3.15.3: five original receipt/lock/shape/redaction fixtures and
six synthetic exact-release, schema, read-only, maintenance and marker
stability cases PASS; plist lint PASS. The staged entry point differed
only in private check output root. One sanctioned transaction produced
real OBSERVED at 21:26:42 MSK. Both 44-FZ and 223-FZ latest legacy
runs were COMPLETED_WITH_ERRORS, stage DONE, 0 items, error flag true;
their last record changes were about 806 minutes old. The observation
is recent; neither legacy records nor SOAP archive are fresh or
complete. No absence-of-procurements inference.

## Remaining release boundary

Matching AMC consumer must accept only new release hash and same
reader hash without changing source freshness/HOLD semantics.
Independent review must evaluate exact runner/plist/readback and
consumer pair. Recheck live marker before any approved cutover;
if changed, stop rather than relaxing the pin. Preserve exact
production runner/plist and current receipt before switching.
After separate approval, retain one launch label and one writer,
verified natural 300-second observation and panel readback;
do not kickstart DTR, call EIS or replay failures. On failure revert
only the sidecar/consumer exact preimages and preserve all evidence.
Old runtime remains bound to the old reader until such approval.
