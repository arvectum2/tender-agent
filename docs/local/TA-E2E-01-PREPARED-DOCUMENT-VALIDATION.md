# TA-AMC-END-TO-END-01 — prepared-document source validation

A private bounded validator normalizes the two existing candidate receipt
forms, without new API, storage, DB, source request or Data Platform calls:

* 44-FZ prepared public document-page DOCX: rebind exact page/original
  receipt using `edition_links.qualify_reuse`, then the stock DOCX guard.
* RI223 prepared RAR: recreate the exact prepared descriptor from held
  notice XML and existing official UID/source metadata; bind original and
  returned member byte hashes to the already-held receipt. Do not extract
  a second time. Unsafe/unsupported member inspection is preserved as
  NEEDS_REVIEW with no projectable child units.

The limited formats here are not a new general document ingestion engine.
The existing archival inventory/case adapters, document-store, recovery,
canonical service and analysis paths stay separate and unchanged.

The caller must independently admit each supplied source, current-edition
and extraction receipt pin. `ta.current-edition-admission/1` is a private
input descriptor for a future trusted current-source producer, not a new
authority or an implemented current-source pipeline. The validator compares
law, registry, exact edition, source kind/digest and recent observation
(1-hour candidate check). It reports absent, different, stale or matched
**supplied pin**; current-live status remains false even on exact match.
No mutation of existing historical source observations or inference of
eligibility/current market coverage.

Optional private `ta.prepared-local-extraction/1` descriptors carry exact
original receipt SHA, per-document/member key and content SHA, supplied
processing metadata/status, text SHA and character count, plus aware
observation. The actual held text bytes are verified and never returned
in the summary. These descriptors bridge already-admitted extraction
evidence only; they cannot establish that extraction actually ran in the
absence of independently verified input custody. No receipt is emitted by
a new extractor and no processing service is invoked.

States separate not attempted, failed, unsupported, empty, truncated,
unresolved OCR, unknown metadata and exact recorded text projection.
Reuses existing processing-gap/OCR review semantics, and requires explicit
PDF OCR coverage metadata before recording that projection. A recorded
text projection does not prove complete page, table or semantic field
coverage. Original, text, archive and metadata bounds fail closed.
Unknown/unsupported values are not transformed into a negative finding.

Every result has current-live, source-inventory completeness, semantic
completeness, index-authorized and registration-authorized flags false.
A validated source receipt and extraction summary must not be treated as
owner decision or permission. No current provider request, real original
acquisition, migration, or production activation was performed.
