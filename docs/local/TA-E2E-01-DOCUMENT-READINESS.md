# TA-AMC-END-TO-END-01 · Document acquisition and coverage checkpoint

Candidate only. This change never authorizes an external source retry, runtime
switch, source/DB replacement, automatic final analysis, or an AMC write.

- 44-FZ public HTML evidence is scoped by artifact type and exact SHA-256.
  Exact retries reuse verified bytes; changed editions create new files.
  Legacy file/row pairs are reused only when they still match SHA and metadata.
  Conflicted legacy evidence is held and is not reconstructed. The offline
  archived deadline reader accepts a record's exact legacy or exact SHA path;
  evidence stays historical, not current confirmation. Its existing multi-row
  ambiguous input guard remains in place.
- The 44-FZ provider attaches the selected notice edition, even when an
  independently active clarification precedes it. Clarifications are not
  erroneously treated as notice versions. This does not yet automatically
  collect auxiliary attachments into the full diligence corpus.
- The exact same 44-FZ attachment identity/revision does not reset an existing
  original, extracted text, or processing metadata to pending. Distinct
  registered attachments can share a displayed filename without replacing
  each other. An unchanged UID with conflicting edition provenance holds for
  explicit reconciliation, and the existing DB cross-edition SHA constraint
  is unchanged. General all-edition analysis/reconciliation remains a separate
  change.
- The existing preparation result/status/job interfaces expose
  `document_coverage` v1. The legacy `ready_for_analysis` indicates search/index
  readiness, not completeness. Coverage distinguishes unattempted, download
  failure/skipped, absent metadata, unsupported, extraction failure, truncated
  and unresolved OCR states from a recorded projection. These are metadata
  diagnostics; no original bytes, paths, URLs, or source document text are
  returned. It does not assert expected-inventory completeness or validate
  extracted facts.
- Existing narrowed index-recovery refuses explicit truncation and unresolved
  OCR page evidence even if prior generic review did not flag the document.
  Archive, ZIP, DOC/PDF/OCR and index admission are not widened by this patch.

## Observed retained real check (read only)

One historical 44-FZ notice: its exact XML, five declared and retained
attachments, and local extraction metadata were checked in place.
Source-inventory SHA, capture receipt SHA, XML SHA, attachment IDs, byte lengths
and all five hashes matched. The three DOCX extracts retained every normalized
nonempty paragraph in their directly inspected parts, including three observed
tables as paragraphs, not identified structured table coordinates. The old DOC
and one-page PDF had local nonempty text; no claim of fully preserved layout or
table structure. No current live edition, additional live sources, general OCR
recall, complete evidence-linked semantics, AMC write, or 72-hour run observed.

The integration gate for AC05/11/14 remains open pending independent candidate
acceptance, an exact production source/runtime acceptance, native scheduled
document acquisition after a verified current notice, a separately observed
expected inventory, full extraction/deduplicated refresh checks, and real
coverage beyond this single archived case.
