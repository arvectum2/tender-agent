# RI223 time fields: manual review until official business semantics are established

## Source evidence, 27 December 2026

Seven already verified 25 December RI223 archives for selector 77 yield
629 raw purchaseNotice XML records and 610 distinct screened notices.
All 629 publicationDateTime values lack an explicit offset. Of the
submissionCloseDateTime fields, 486 are offset-free and 143 are absent.
No source requests, new archive requests, database updates or portal changes
were made for this analysis.

All 629 XML documents declare the same version-specific schema location:

- [TFF-16.2 purchase.xsd](https://zakupki.gov.ru/223/integration/schema/TFF-16.2/purchase.xsd)

The public schema URL was not readable through the web research client.
One direct static-document GET returned HTTP 200 and an HTML browser-check
page, not an XSD. No browser-check circumvention or repeat was attempted.
The operator's [official announcement of TFF 16.0 documents](https://t.me/s/gis_eiszakupki?before=2726)
links [requirements 16.0](https://zakupki.gov.ru/epz/main/public/download/downloadDocument.html?id=43020)
and [schemas 16.0](https://zakupki.gov.ru/epz/main/public/download/downloadDocument.html?id=43019).
Those are earlier versions, not evidence of the 16.2 field semantics.

The declared customer timezone fields in this one Moscow-selected archive
are diverse: offset values -1, 0, 2, 3, 4, 5, 6, 7 and 8, with labels
expressing offsets relative to Moscow (not UTC). This demonstrates that
selector 77 is not a time zone. The presence of a customer timezone
description does not establish the clock used by either date field.

[W3C XML Schema 1.1 Part 2, dateTime](https://www.w3.org/TR/xmlschema11-2/#dateTime)
and [XML Schema 1.0, dateTime](https://www.w3.org/TR/xmlschema-2/#dateTime) distinguish
a dateTime with an explicit offset from one without it. Comparisons across
the two are only partially ordered absent additional information. Such
generic datatype specifications do **not** supply a registry-specific
business timezone or authorize using a machine's local timezone.

Current conclusion: no authoritative evidence found that naive RI223
publicationDateTime or submissionCloseDateTime represents UTC, Moscow time,
the buyer's clock, the organizer's clock or the electronic platform's clock.
The existing relative revision ordering on the same declared buyer clock
does not establish absolute deadline or publication time.

## Conservative manual-review handoff

The current strict `tender.dtr-soap-active-shortlist/1` schema and existing
producer/reader remain unchanged. The pure helper
`soap_discovery.ri223_clock_review.metadata_for_notice` proposes a separate
`tender.dtr-ri223-clock-review/1` envelope for only an already
receipt-verified `purchaseNotice` requiring manual time review. Join on
law, registry number, revision and original notice SHA-256. It does not read
a database, retrieve a card, make a request, or choose which candidate is
eligible. It is not wired to the current scheduled collector or portal.

- Valid naive scalar: preserve the decoded, trimmed XML scalar's literal
  wall clock; state SOURCE_WALL_CLOCK_UNCONFIRMED and UTC null.
- Absent deadline: SOURCE_ABSENT and both displayed scalar and UTC null.
- Malformed, unsafe or contradictory scalar: SOURCE_INVALID_OR_CONTRADICTORY,
  no raw value or UTC exposed.
- Explicit supported offset, consistent with the existing parser: only
  that field may carry its explicit source offset and normalized UTC.
  It does not resolve any other ambiguous time field.
- When both fields have explicit verified offsets, no time-review
  envelope is required. This is not a legal status/eligibility assertion.

For a card requiring review display, for example:
`Срок в источнике: 2026-12-29 10:00:00 (часовой пояс не подтвержден)`.
Do not show a countdown, Moscow/UTC label, inferred expiry/non-expiry,
definitive chronological comparison to the current clock, or bid eligibility.
The manual review output has automatic_expiry_allowed=false,
live_status_verified=false and eligibility_verified=false. Preserve the
existing price and scope admission; an uncertain clock does not add a
disqualified or over-budget record to the actionable shortlist.

## Evidence necessary for absolute normalization

1. Obtain the operator-published matching TFF 16.2 archive / XSD and
   accompanying semantic description through the official Documents section,
   with source publication/version, retrieval UTC and SHA-256. Do not rely on
   an unofficial mirror or earlier version as sole authority.
2. Identify the exact `purchaseNoticeData/publicationDateTime` and
   `purchaseNoticeData/submissionCloseDateTime` declarations, type restrictions
   and operator's business clock rule for each independently. An xsd:dateTime
   type alone is insufficient. Determine whether time zone depends on
   buyer, publishing organization, organizer, platform or another field,
   and whether the offset is Moscow-relative or UTC-relative.
3. Match retained or separately authorized official card/notice evidence
   to the same registry, revision and archive original hash. Compare at least
   two different declared time zones and a boundary-day example; a small
   concordant example is confirmation of the documented rule, not a
   replacement for the rule.
4. Implement version- and field-specific normalization only after independent
   review, and coordinate an explicit producer/reader schema adoption.
   Unsupported or contradictory cases remain manual review. A known time
   alone does not establish current card status, cancellation completeness,
   coverage or eligibility.

No step in this document authorizes a provider request, schedule change,
production deployment, expansion of region scope or application submission.
