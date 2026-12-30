# TA-AMC-END-TO-END-01 — RI223 RAR exact-response candidate

The eight archival IN controls contain one unconfirmed RAR original.
The existing RI223 parser and RAR member projector support source-bound
originals, but the narrow public HTML-review URL validator deliberately
accepts different endpoints from the exact integration notice reference
`https://int.zakupki.gov.ru/eis-integration/filestore/public/file/fz223/<uid>`.
Do not broaden that public HTML route or substitute a different URL.

`ri223_rar_capture.prepare_rar_capture` is disabled by default. It binds a
single exact RI223 purchaseNotice edition by verified XML SHA (stock
inventory parser), declared UID/name/URL digest, source archive/chain
pins, observed source timestamp and 8,000,000-byte bound. The caller
must already have independently admitted source custody and a trusted
transport; a source hash or equality with a plan hash is not permission.
The candidate has no network function or CLI, and no existing runtime
caller was changed.

The one-shot receiver requires an independently approved exact prepared
plan, HTTP 200, trusted direct/non-redirected exact final URL, bounded
RAR4/5 bytes, non-HTML response, and an aware observation no earlier than
the source observation and no later than trusted current time. If
absolute publication time is known, chronology also checks that value.
A source-declared naive publication timestamp leaves UTC unknown; the
receipt does not manufacture an instant.

Preserve the original bytes and digest; call the existing bounded
`extract_ri223_rar_members` once on a private temporary original. Safe
member bytes and their hashes are returned separately. Unsupported,
ambiguous, encrypted or unsafe member inspection remains NEEDS_REVIEW
with no child bytes; this is not a claim of absent documents. The stock
extractor additionally checks listing identity and hard/symbolic link
markers before any member stream (fail closed), alongside its original
traversal/depth/extension/size/count/ratio/time guards.

Local fixture checks only. No current legal status, full semantic
extraction, registration, indexing, or provider call authorization.
Current official revision and eligibility, separate finite source
admission, canonical service custody/child registration using the
already inspected member bytes, and the composed runtime/independent
gate remain mandatory. Do not repeat extraction or download merely to
produce another receipt. The prior archive-acquisition dry-run remains
unchanged with cap0 and RAR hold until those prerequisites are met.
