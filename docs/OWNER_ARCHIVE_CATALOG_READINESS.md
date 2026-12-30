# Historical SOAP controls: catalog readiness

This is an offline analytical exercise on a sealed archive seed, not a live
search or production acceptance. Use the existing DTR strict namespace/identity
projector and the existing owner-analysis catalog; do not create a divergent
catalog or register. The caller verifies exact archive bytes and individual XML
member bytes independently. The new pure adapter verifies the XML digest,
edition, registry identity, law and document type, and validates values
against the deployed catalog. It returns exact XML leaf locator and text
digest alongside the excerpt for private review. It has no database or
network side effects, and does not produce an admitted assertion.

## Actual retained-control replay, 2026-12-30

- Frozen source report observed 2026-12-29 03:09:04 UTC, SHA-256
  `595abe898c257ee3da67a409cc89de2c0c0af631fcf25a7c7cad289ddbadd3f8`.
- Seed: `fe1654776a0cb1635072d6a23a4cd72709f4d2896c45b49201d57c40522b29bc`,
  20 historical controls, 10 per law; selected six distinct records at indexes
  0, 2, 7, 10, 11, 13 (two IN and one OUT per law). The already reviewed
  primary end-to-end case is not in this six-case subset.
- Catalog v1.2.0, 175 field definitions, SHA-256
  `f170c8005753ee845edc63ae3f0d5212eedcec42be4077d55834f83ef00432a0`.
- All six ZIP hash, unique member name, XML hash, source identity and edition
  checks passed. All 30 observed field values agreed with stock DTR projection.
  No external lookup, attachment fetch, database or registry update was made.
- 36 tested scalar slots (6 per control): purchase number, title, buyer,
  publication timestamp, deadline timestamp and NMC. 30 archived observations;
  5 local timestamps without explicit offsets held, 1 absent deadline held.
  44-FZ: 18/18 (EF/EOK/EZK); 223-FZ: 12/18, with 6 explicit holds.
- All six numeric prices were represented exactly in minor units; no
  rounding or default currency substitution, no lot sum assumptions.
- An older edition of one 223-FZ control showed naive local dates whose
  lexically apparent deadline predates that edition's publication. This is
  not a certified time comparison or current open/closed status. A missing
  223-FZ deadline likewise says nothing about eligibility or requirements.
- In each case six substantive fields (license/staff, payment, guarantees,
  direct costs) stay in explicit required-document-coverage-unverified buckets.
  There are 36 such unresolved slots; they are not analyzed negative findings.
  A notice-level observation does not prove an attachment was obtained or read.
- The original reference-level replay is retained in a private, non-Git file;
  SHA-256 `1124e7cc99eac521ad6a8dd094ad58293216356b0ef9ffdae186eba7e3e2f253`.
  No buyer names, procurement numbers, raw XML, or source path are stored here.

## AC06–08 limits

These controls contribute source-side catalog typing, exact provenance and
specific unknown-reason evidence. They do not prove saved structured cards,
coverage of all 175 fields, ordinary-chat writes, or correct AMC state.
Do not count them as six newly created cards or six E2E PASS. No production
activation is part of this increment.

The next useful integration increment is to use an already admitted original
notice as input for exact scalar readiness in the existing typed analysis
preflight, preserving separate notice vs attachment coverage and source
editions. A 223-FZ naive timestamp must remain unavailable to a UTC field
until an independently admitted clock-mapping rule exists. A multi-lot
initialSum requires lot-specific identity. Use the existing assertion
authorization and coverage readback, not a parallel write service or census.

## R2 independent adverse review

A publication timestamp with an explicit offset after the immutable archive
observation cannot be accepted as an observed publication. This now reports
`PUBLICATION_AFTER_ARCHIVE_OBSERVATION`, no typed value, and the unchanged
raw witness/digest. Tests include a next-day UTC case, +1 microsecond Moscow
case, exact equality, explicit-offset 223, and unchanged naive timestamps.
A deadline before publication of a later edition is not rejected or treated
as a current status. Replaying the same six real controls after this change
produced byte-for-byte identical aggregate/private evidence, the same
SHA-256 shown above; 113 tests + 8 subtests passed in the R2 test run.
