# Passive EIS archive evidence (F4)

`read_admitted_eis_observations` is an offline read-side adapter over `FullQueue`.
It reads only sealed VERIFIED closed-day cells selected by the caller, validates
receipt/blob bindings through the existing reader before/after, preserves every
notice edition and raw XML location (including duplicates across source cells),
and fails the whole batch on conflicting same-revision bytes, changed receipt,
rejected member, unexpected count or explicit memory bounds. It also retains
archived cancellation events as events; no current legal status is inferred.

The result is bounded to 256 distinct cells, 10,000 documents and 64 MiB encoded
observations. Split a larger **explicit** scope into batches; a limit error is
not a partial result. The manifest represents only the supplied dated scope,
and always states market_complete=false. Non-VERIFIED cells are not read and
remain visible; contract/buyer region and lot remain UNKNOWN unless there is
separate evidence. Archive region is a source selector only; 44-FZ method is
UNKNOWN where not provided by the existing parser. No provider requests,
profile screening, storage mutation, admission grant, current market
assertion, registration or production import is performed.

The manifest hashes ordered wire records and identifies each source cell's
receipt chain. This is a deterministic evidence description, not a substitute
for independently pinned actual grant/source authority or atomic database
admission. No additional database, XML parser, or DA scheduler is introduced.
