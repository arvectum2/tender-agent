# EIS catalog and bulk source discovery: exact next read-only step

2026-12-27. No SOAP, archive GET or scheduling changes performed.

## First-party sources checked

- [Treasury's EIS service page](https://roskazna.gov.ru/gis/eis-zakupki-gov-ru).
- [Treasury technical-format notice](https://tomsk.roskazna.gov.ru/press/281553)
  points to the official technical-information area.
- [EIS official registration announcement](https://t.me/s/gis_eiszakupki/1974)
  identifies the registered getDocsIP/getDocsLE machine-readable services
  and the former FTP ending 1 January 2025. It directs readers to the
  current TFF album and service instruction.
- The [official service instruction](https://zakupki.gov.ru/epz/main/public/download/downloadDocument.html?id=41500)
  and [TFF document section](https://zakupki.gov.ru/epz/main/public/document/view.html?searchString=&sectionId=432&strictEqual=false)
  were inaccessible to the web research client. No current official XSD
  was located in the bounded local EIS source-corpus and checked repository
  paths. No first-party exact current orgRegion list, nationwide wildcard,
  archive aggregation across regions, or numeric quota was verified.
  Therefore continue the existing approved SOAP route, not obsolete FTP,
  guessed wildcard, scraping around a restriction or inferred bulk API.

See TA_DTR_COVERAGE_GROWTH_PLAN.md for why the old 99-code fallback and
July historical 44-FZ measurement are not an authoritative catalog.

## One bounded descriptor-discovery request (not catalog verification)

The repository's existing SOAP template and client already define
getNsiRequest(nsiCode44="nsiAllList", nsiKind="all"). This is the only
candidate selector justified by the existing source, and is a descriptor
discovery step, not a claim that it returns the current orgRegion values.
The old getNsiOrgRegion script used a fallback instead of captured data.
The native OfficialTransport currently accepts only the
getDocsByOrgRegionResponse identity: do not call getNsi via it unchanged,
or repurpose the broad legacy diagnostic with unexpected method/network
behavior. A new tiny NSI response-specific path, using the existing
native direct transport and SOAP template, is required and must first
be exercised offline with the exact intended command/fixture.

Proposed one owner approval: authorize one explicit getNsiRequest POST
with only those two fixed selection fields, using the already configured
authenticated official getDocsIP endpoint. No SOAP retries. No automated
archive GET in the first step. Current shadow is untouched. Use the
same private owner runtime environment/credential (never print token),
normal TLS verification, hostname checks, no redirect, no proxy bypass
changes, max 2 MiB UTF-8 XML and existing connection limits. One private
immutable intent before dispatch; do not perform this diagnostic while
the scheduled collector is active or in a provider wait/HOLD state.
Respect the shared source dispatcher lock and fresh Governor; coordinate
with current pilot to prevent overlapping requests. If these cannot be
safely established, defer the diagnostic to after the pilot.

Response validation:
- Require successful HTTPS status and allowed origin; XML body only,
  explicit size/encoding limits, reject DTD/entities, SOAP Fault,
  errors, echo request, missing/ambiguous response or contradictory
  noData/links. Require exactly one expected SOAP response inside
  the SOAP body and only response-contained link elements.
- Bind the exact request ID and provider refId where authoritative
  response schema establishes their meaning; unknown/missing reference
  is REVIEW, not silently substituted. Preserve raw private response
  bytes and hash, request/receipt clocks, HTTP code, source status and
  safe exact link-count outcome. No signed URLs or raw error strings in
  chat, Git or dashboard.
- Every returned link must be distinct, allowed official HTTPS,
  no userinfo/fragments or redirects. Retain only the secure listing in
  local owner-only storage. Response with multiple links is not an
  instruction to download them, nor does empty/fault prove regions absent.

Success gives evidence of an exact descriptor listing and which
official document or response schema to inspect; if it does not
positively establish a regional descriptor, remain unknown. A later
separate owner-approved GET for an exact single named catalog archive
is permitted only after the listing and declared type are validated,
with stock ZIP guards and approved byte cap. Never auto-select an
unrelated dictionary. If a descriptor list names a region dictionary,
its exact code must be established from the authentic bytes before a
specific future catalog query. Reusing an authenticated local original
is preferable to a new request.

Actual current region catalog acceptance additionally requires authoritative
source/schema identity, unique normalized codes, active/retired semantics,
property names matching the current definition, retrieved UTC and law
applicability. Rehash immutable source bytes, reject malformed archive
and XML, ambiguity or fallback. No code formula or historical KLADR
default represents the authoritative catalog. Publish only safe derived
metadata and exact coverage; separately approve any new collector scope.

No new provider request or live observer authorization is implied by
this plan. Public first-party documents or an original supplied by
the owner may resolve the catalog definition before any authenticated
query is needed.

## Implemented offline boundary

The pure modules `soap_discovery/nsi_descriptor.py` and
`soap_discovery/nsi_descriptor_receipt.py` validate an exact template
request in memory and return canonical immutable intent metadata
(request hash, endpoint, method, selection, UUID, UTC and one/zero/zero
caps). The raw secret-bearing request is not persisted by these helpers.
The pure response review binds the intent digest, response bytes/hash,
HTTP outcome and observation clock, reports only descriptor status/count,
and denies catalog, market, auto-GET, live-transport and approval claims.
The tests use synthetic bytes and exercise wrong method, selector,
endpoint, request mutations, foreign XML namespace, response/link identity,
HTTP failure, clock regressions and receipt integrity. No live dispatcher
is installed by these modules; the separately authorized transport and
private evidence journal must preserve the verified intent before any
real request and must not interpret a synthetic or unattested receipt
as a completed provider call.

## One-shot native launcher, source-only

`scripts/run_eis_nsi_descriptor_once.py` now prepares the exact existing
getNsiRequest template and uses the stock bounded official transport only
when invoked with the explicit owner-approved one-descriptor flag. Default
dry mode uses a dummy token, loads no real settings, and never dispatches.
Policy pins the current shadow policy, endpoint, fixed selector, one POST,
zero GET, zero retries and 2 MiB XML cap. The staged dry wrapper additionally
denies socket use. No scheduler or database change.

The one-shot runner holds the same shadow pilot lock and queue cycle lock
during validation and dispatch. It refuses the call on eligible archive
work, due plan roll, hold/retry state, incomplete shadow journal, stale
Governor, changed policy or prior local attempt. It seals private intent,
a provisional existing shadow HOLD interlock and dispatch marker before
the one request. Owner must explicitly approve that bounded interlock
effect together with the request: a 429, invalid response, clock regression,
loss of the transport or interrupted process leaves the HOLD in place so
future shadow collection cannot proceed against unresolved provider state.
Only a known descriptor response writes the exact receipt, release intent,
then removes its own byte/identity-matched provisional marker and records
confirmed absence. A foreign HOLD is never removed. No automatic retry.
Owner review is required to reconcile an unresolved marker; do not blindly
remove it or repeat the call. No descriptor response proves current
region codes or legal coverage, and none triggers an archive download.

The live path must not execute until this exact source and stage have
independent acceptance and the owner grants consent for one POST and
the conditional shared interlock. No approval is implied by this document.

## Observed official outcome and next boundary (27 December 2026)

The separately approved exact descriptor POST and exact named archive GET
each completed once. The response was one official HTTPS archive link;
the ZIP contained a single expected XML member, SHA/CRC and strict XML
checked, 249 descriptor records. No region values were returned. No
additional provider query occurred. Current shadow scope is unchanged.

The official XML `nsiAllList` row is described as the list of EIS
dictionaries available through delivery services. Its `isActual`,
`isAvailableForServices`, `dsAllUnloading`, `dsIncUnloading` are true,
consistent with the actual descriptor retrieval. The relevant
`nsiCustomerRegions` row is named "Регионы заказчиков 44ФЗ" and is
actual, but all four observed delivery availability flags
(`isAvailableForServices`, `dsAllUnloading`, `dsIncUnloading`,
`as2Unloading`) are false. `nsiSubjectRF` and `nsiKLADRShort` have
full/incremental DS flags true but service availability false; their
names refer to general territory/address dictionaries, not proven
buyer-region selector semantics. `nsiKLADR` has all delivery flags
false. `nsiEMInfo` is an available list of regional information
systems, not a buyer-region code catalog.

The typed offline reader `soap_discovery/nsi_availability.py`
preserves these exact boolean fields and uses a conservative all-true
condition only as a candidate for further review, not proof of
normative TFF semantics, current code values or allowed live requests.
The current official instruction and XSD were not available to the
public research client; no archived repository source defines those
flag meanings. Therefore do not blindly call nsiCustomerRegions or
substitute a general territory dictionary as authoritative. The
previous 99-code historical July 44 operational measurement remains
historical evidence only, not a current enumeration or 223 authority.

See the scope growth plan for the finite historical selector rollout.
One approved descriptor retrieval does not authorize broader provider
collection or automatic region expansion.
