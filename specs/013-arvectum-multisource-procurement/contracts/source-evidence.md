# Proposed multisource contracts (not installed) — TA-013 / TA-014

Conceptual typed contracts; implementation to pin JSON schema, strict validators and adapter versions. Existing `tender.dtr-soap-owner-latest/1` and `tender.dtr-soap-active-shortlist/1` unchanged. New schema version only after independent review. UTC-aware clocks only after documented conversion; raw clock/declared timezone retained; UNKNOWN null+reason. Decimal prices strings; reject boolean/float as integer/Decimal, schema mismatch/path traversal.

## 1. Admission and dispatch (private)

`source-admission/1`: source_id, authority_id, tenant_id, law/mode, operator official_url, terms/doc locator+revision/hash+observed_utc, allowed method/route/purpose, auth class and scoped credential reference (never value), documented or approved bounded rate/cadence, one actor per governed authority, finite operation budgets (list/pages/detail/docs/archives/bytes/time/disk), stop/Retry-After, access_cost_rub Decimal+evidence, approved_scope+owner decision/time, independent review ref, expiry. NOT_ADMITTED/REVIEW/ADMITTED/PAUSED/REVOKED; only exact ADMITTED within clock/scope/limits dispatches. Missing authority/rate/cost/access evidence blocks scheduling.

`source-operation/1`: run_id, operation ID and intent SHA, authority/tenant, admission SHA, profile scope + operation, safe locator ref/hash, observed/dispatch UTC, request ordinal/cell/cursor/plan SHA, private request binding before dispatch. Terminal only after valid exact result; uncertain/crash unresolved intent, no auto replay. Response hash, bytes, status/classification, bounded reasons, next eligible UTC under governor. Shared authority HOLD across profile lanes. No credentials/signed URL in report. Untrusted provider data.

`source-scope/1`: authority/source/profile/law/mode/tenant, exact region/type/date/window/cursor selectors, item/cell identities where known, total denominator nullable+provenance, per-state count NOT_DUE/QUEUED/IN_PROGRESS/OBSERVED/COVERED_EMPTY/PARTIAL/HELD/UNKNOWN/FAILED/CANCELLED, completeness criteria, observed UTC, latest attempt and last success separate. COVERED_EMPTY only verified authoritative finite scope and complete enumeration/no data; never law/market generalization. Links above execution max stay pending/HOLD, no truncation. Preserve receipt IDs, no re-list verified cell. Reconcile known denominator; unknown denominator !=0.

## 2. Data model and custody

`notice-evidence/1`: source_key=(authority,procedure_namespace,native_id,lot_id), source revision ID or qualified ordering witness, notice/procedure mode, buyer vs organizer distinct nullable labels/IDs, published and deadline raw+offset/provenance/UTC nullable, title, lot/position codes/descriptions/quantity/unit, price_decimal/currency/price_basis/status, canonical official locator (safe non-transient), observation and original/artifact hash+parser. Only exact authoritative mapping can alias across sources. IDs can collide; uncertain revisions preserve conflict. Unknown time, price, mode => review; retain until verified expiration/cancellation; unknown source not withdrawal.

`document-inventory/1`: notice_key+revision SHA, enumeration method/evidence/completeness, per-item native doc identity, kind (NOTICE, TECHNICAL_SPEC, CONTRACT_DRAFT, PRICING, QUALIFICATION, POSITION, SIGNATURE, OTHER, IN_CARD), expected name/type/size, published raw/UTC, stable source locator or bounded private ref, required relevance, acquisition receipt+original hash/size, AV/extraction state, derived SHA+page/row/cell evidence, missing reason enum (NOT_AVAILABLE, AUTH_REQUIRED, EXPIRED_LINK, LIMIT, SOURCE_UNKNOWN, SCHEMA_CHANGED, CORRUPT, UNSUPPORTED, QUARANTINE, PENDING, EXTRACTION_FAILED, OTHER_REVIEW), observed UTC. All observed IDs incl signatures accounted, authorized signature bytes retained/hashed where allowed, LLM parse optional. Distinct inventory_complete (all advertised IDs and dispositions), advertised_originals_total (nullable), originals_acquired, all_advertised_originals_complete (only verified full original set), required_packet_complete (material qualification subset) flags. Pending/missing originals remain visible even if optional; inventory_complete alone never proves acquisition. Hash integrity is not signature trust.

Original bytes existing controlled store and immutable manifests, safe logical refs/hash, no raw absolute path in public docs/AMC. Parent/child archive derived tracked; bounded size/depth/count, no symlink/path escape/macros, hold uncertain AV, never execute embedded content. Reuse existing original custody and decoder contracts. No provider raw payloads, documents, credentials, signed URLs or customer data in Git/external AI.

## 3. Profile qualification and owner projection

`qualification/1`: profile_id+policy version/SHA, source key/revision/inventory SHA, matched codes/keywords/fields/positions, OPEN_VERIFIED/REVIEW/NOT_OPEN with source evidence, price/mode/remote/rights/experience/license/cash/deadline independently sourced checks with reason/cited document/page/row. Separate metadata and interpreted qualification. Model/prompt version, extracted pins, required fields/completeness. REVIEW if any material evidence unresolved, stale/conflicting or blocked. Recommendation NOT_RECOMMENDED/REVIEW/RECOMMENDED_FOR_OWNER_REVIEW, no legal GO/bid/action. inventory_complete, all_advertised_originals_complete and required_packet_complete are explicitly distinct; incomplete required packet cannot recommend; optional missing original prevents full-original completion, remains visible. Owner labor scenario separate direct costs.

`owner-multisource-report/1` proposed: publication_utc, observed_at_utc, profile_id, policy/revision SHA, per-source scope/coverage summaries and stage counts, immutable rows referencing evidence with title, buyer, price/currency, deadline raw+UTC, law/mode, official URL, source name, qualified status/reasons, document state, inventory_complete, originals_acquired/advertised_originals_total, all_advertised_originals_complete, required_packet_complete and missing count (nullable if unknown). Safe derived data, no provider calls from reader. Exact source ID and dedup proven mapping; national completeness unknown/false unless full proven denominator. Company namespaces/views separate. Manual controls distinctly labeled no discovery claim.

Pointer: private atomic latest (immutable relative report root, report+rows SHA, policy/profile/version, observed/publication), separate typed latest attempt clock/status/reason, bounded path, regular file/no symlink/owner+mode, journal custody. Report publication refresh not source observation. Reader distinguishes failed latest attempt from historical verified, rejects hash/time mismatch; no fallback as current. Preserve accepted DTR pointer and source data until admitted new version; UI not collection authority.

## 4. Contract-level test vectors

- Exact OKPD2 62.01 matched, 620/162 no prefix; absent code website support matched, unrelated 62 review/excluded. Price 2,000,000 accepted, 2,000,000.01 rejected, missing/foreign currency review; non-open sole-source and limited invitation vs verified open small purchase.
- Same ID two authorities distinct, proven alias dedup with coverage intact; same buyer/amount/date unrelated remain separate; changed edition resets qualification.
- Verified finite no-data => covered empty; unverified NSI descriptors and false service flags never admit region/whole market. Listing >2 archives retained/resumed with ≤2 GET/tick and no repeat POST; crash/429/unknown no replay; verified existing cell unchanged.
- Naive 223 deadline and expired doc URL review; 6 inventory IDs incl signature, 5 originals + one restricted material draft => incomplete required & REVIEW even if model claims GO; if the missing item is optional signature instead, inventory may complete and required packet may complete but full-original completion false and missing item still visible; clean required binding may recommend for owner review, not bid.
- Foreign URL, malicious nested archive/path escape, symlink and forged receipt rejected. Latest attempt failed with old valid report => historical, not fresh/zero. One governed authority shared across profiles, no second dispatch via profile alias.

## 31.12.2026 — internal finite catalog query (SOURCE candidate)

FR-023 / AC14 first offline slice, also shared with TA-014 AC11 and downstream
AMC Spec003. Read-only `TenderRepository.search_admitted_tenders(admitted_tender_ids,
query: CatalogQuery) -> CatalogPage` over existing `procurement_tenders` rows.
Caller must supply an explicit server-derived tuple of at most 5000 distinct
canonical row UUIDs, after authorized metadata scope/entitlement checks. Empty
scope returns empty without querying; missing admitted rows produce PARTIAL.
This is NOT a tenancy grant, public API, corpus inventory, provider call, an
immutable revision/lot identity, or a new registry. The existing legacy
projection is mutable and unscoped, so never accept these IDs from clients or
infer publicity from source values. No HTTP route is added. The caller's
production ACL, authoritative revision proof, scale/index plan and actual AMC
local query remain open before release (FR-021, FR-024, AC12–14).

- `CatalogQuery`: `laws` (44fz/223fz/commercial/UNKNOWN), `purchase_methods`,
  `regions` are bounded multi-label selectors (OR within, AND across). Empty
  means no restriction. `source` and region/method labels compare exact
  casefold; `buyer` and `text` are bounded literal substring, `buyer_inn` exact.
  `text` searches title and stored external/registry identifiers. `currency`
  is a stored three-letter code, required for inclusive `price_from/to`
  Decimal bounds. `deadline_from/to` need an aware datetime, inclusive;
  unzoned stored deadline remains UNKNOWN. `unknown_fields` selects records
  missing every requested field and cannot overlap a known filter for the
  same field. Unknown is never zero. `limit` 1–100, `offset` 0–5000. Sorted
  by exact row ID within the same read; offset is not a snapshot/cursor.
- Returned row fields are `id, source, external_id, registry_number, title,
  law, purchase_method, region, buyer, buyer_inn, price, currency, deadline,
  unknown_fields, value_basis=LEGACY_CURRENT_PROJECTION`. Stored legacy values
  are not independently accepted official facts. Existing float NMC is
  converted through its decimal string for consistent comparison, not new
  minor-unit source precision. No status: transport `completed` can differ
  from legal state. No clickable source URLs or raw payload, attachments,
  owner decisions, profile ranks, permissions or other tenant data.
- Method is only the existing public 44-FZ parser's stored native procedure
  code label when the exact EIS source/registry, raw/discovery law and identity,
  HTTPS official card path and registry parameter agree. It is a retained
  observation, not a proven current legal method/revision. 223 `purchaseCodeName`
  exists in DTR Notice projection but is not retained by this current domain
  row; remains UNKNOWN. No XML selector/title inference. Query selects only
  seven explicit JSON method metadata scalars, never the full raw payload.
- `CatalogPage`: `scope_count/read_count/missing_count/matched_count`,
  `coverage_state=FINITE_ADMITTED_PROJECTION|PARTIAL_ADMITTED_PROJECTION`,
  `market_coverage=UNKNOWN`. `facets` key law/purchase_method/region/source/currency,
  known label counts only; same casefold labels collapse. `unknown_counts` for
  law/purchase_method/region/buyer/buyer_inn/price/currency/deadline count missing
  values in the entire matched authorized finite subset, not page or market.
  An empty subset is never proof of national market absence.

Offline acceptance here checks existing repository SQL against synthetic
in-memory rows: one ID-bounded SELECT, no result/aggregate/metadata outside
scope, no autoflush of pending writes, no full raw payload or provider access,
no broad loading; method parser round-trip and hostile mismatches; OR/AND,
amount/currency and UTC boundaries, unknown-vs-zero and stable page ordering.
Actual Postgres deployment, ACL admission, immutable revisions, production
index performance, complete source evidence, source crawl, profiles and real
AMC remain OPEN; no existing Spec013/014/015/016 criterion is closed here.

Next source-envelope binding must reuse the existing controlled readers, not
invent coverage from this query: `scripts/research/read_sibur_dp_projection.py`
(DP SDK validated capture membership/pages/hash),
`scripts/ops/read_sibur_source_status.py` (freshness),
`scripts/ops/read_geh_capture_coverage.py` (receipt/page/freshness), and
`src/modules/owner_manual_register/chat_source.py` (market candidates versus
independent DTR coverage). Join only exact admitted source/tenant/revision
receipts; a source reader's partial/unknown scope is not cured by successful
finite-result pagination. This slice neither invokes those readers nor
changes source access, providers, schedules or the runtime.

### Internal authenticated composition — separate SOURCE candidate

`src/tender_research/admitted_catalog_service.py` is an injectable read-only
service, not an admitted route or source authority. The existing SaaS
`saas_foundation.service.require_tenant` derives tenant/customer/member/token
from current active bearer identity, member, tenant and plan/entitlement;
`role_required` and `legal_required` retain existing pilot auth/legal gates.
The client provides only `CatalogQuery`; never tenant, UUID roster, resolver
or grant. The server must inject an authoritative `CatalogScopeResolver`.
`AdmittedCatalogScope` binds the exact derived principal, bounded canonical
UUID roster and SHA-256 of the admitted source/grant envelope. A digest is
continuity evidence, not proof of grant authenticity by itself. No resolver
is wired in production. Missing, denied, foreign, invalid or changed scope
fails closed; an explicit admitted empty roster is different from denial.
The service rejects a dirty session, uses no autoflush or persistence,
performs the existing bounded read, rechecks identity/legal and resolves
scope again before returning any rows, counts or facets. These same-session
checks are not proof of concurrent-revocation behavior under the deployed
DB isolation level; actual transaction/authorization tests are still needed.
Never expose tokens, raw resolver errors, grant digests or roster to clients.

Why the resolver is NOT available yet: existing `procurement_tenders` has
source/external ID uniqueness but no tenant/public grant or immutable
revision entitlement. `SaasTenant`/`SaasMember` authenticate the tenant,
not source visibility. `CompanyDiscoveryRun.results_json` is a tenant/profile
run snapshot with source-platform/external-ID pairs, not a proven canonical
UUID admission roster. `owner_manual_tenders` is the distinct owner register;
`chat_source.market_candidates` is finite DTR candidate evidence, not grants.
`TenderAsyncIndexReceipt` records collection/chunk indexing custody, not
procurement metadata visibility. Existing DP/source coverage readers prove
capture membership/freshness within their own scopes, not permission to join
all legacy rows. Legacy unscoped tender_research routes cannot be reused as
an authorized catalog. Do not infer public entitlement from source name or
registry number, re-fetch per profile, or join private decisions as scope.

Required next authority: use the existing TA/DP ownership boundary to bind
current, non-revoked authenticated tenant/member/public entitlement + exact
admitted source scope/receipt + native source identity/lot/revision/raw SHA
+ verified binding to existing current procurement UUID. Handle conflicting
and missing identity/receipt/visibility fail-closed; verify grants and
transaction consistency at the same authority, not through AMC SQL or
client identities. Existing owner AMC identity is a separate contour from
SaaS bearer; no implicit mapping between the two. No real integration until
that mapping/authorization is independently accepted. This is the remaining
FR-021/024 and AC12/13 gate; no new registry or source collector authorized.

Synthetic fixture `tests/tender_research/catalog_service_fixture.py` uses the
actual existing SaaS auth models/functions and real in-memory SQLite SQLAlchemy
ProcurementTender repository, with two synthetic tenants, one explicitly
shared public ID, distinct restricted IDs and a denied unadmitted row. Only
the test fixture creates a source roster. It produces exact CatalogPage JSON
for AMC's source fixture adapter, including partial and empty coverage. Tests
exercise cross-tenant isolation, invalid/absent/changed grants, auth token
revocation and legal denial, unauthorized input and no writes; no live ACL,
DB, provider, receipt or production acceptance is claimed.

### Exact public EIS singleton admission — SOURCE only

One finite metadata-only pilot can use an existing held public 44-FZ official
notice and an independently authorized existing canonical row. The optional
server-only `EisPublicSingletonResolver` reuses `HeldCaseDocuments` custody,
the strict SOAP XML parser, and the existing singleton ID-bounded catalog
repository. No new DB/table, acquisition, public route, grant writer, or
owner Deal join; no automatic approval from a public notice or SHA.

Proposed private `ta.eis-public-singleton-admission/1` receipt names only an
authority reference: exact tenant/customer/member permitted by current SaaS
auth, purpose PUBLIC_EIS_ARCHIVED_METADATA_ONLY, expiry, owner decision,
independent review and source admission SHA references; exact native notice
number+version+original SHA and existing inventory/binary/extract receipt
pins; existing canonical UUID + content SHA + exact admissible projected
metadata SHA. No tender fields or credentials stored in this receipt.
The separately approved server configuration must pin this exact receipt
and existing private source root; the owner decision/IA/admission references
must be independently verified as genuine before it is ever installed.
Hash syntax/possession alone is not authorization. No such real grant exists
in this candidate; no change to source-specific approval procedure.

Each resolve reads the pinned private receipt, validates the currently
authenticated identity and window, checks original bytes/revision and the
single existing canonical row's source/native/UUID/hash/metadata, compares
known comparable source title, buyer, price and deadline, rechecks the
receipt, returns one scope only. All other exposed metadata must be explicitly
qualified by the independent admission review of the exact projection
digest; unknown remains unknown. Source must be historical official 44-FZ
notice XML, not a current market claim. Empty/foreign/conflicting/missing
row or revoked/expired/missing/changed receipt denies access. No source or
authorization derived from a client parameter. Existing composition rechecks
identity/scope and additionally compares the actual returned page to the
exact private projected singleton witness using the same producer filtering,
not a second domain algorithm; prevents mid-read inconsistent content/counts.
Actual Postgres transaction/revocation and ARC/AMC owner identity mapping
remain separate operational prerequisites.

Candidate real case for review only: public procurement
0372200119126000028, archived version 1 (previous official original SHA
d5f3c151351f42f9fefb9698335bbad266f98f685221e51cb255c109a8a4efd8).
The historical source document evidence exists. The canonical UUID/content
and metadata binding, owner→SaaS member mapping and exact owner+IA read
admission are NOT established. Do not substitute its owner Deal, infer a
grant, create a row, or query a guessed UUID. First read exact authorized
native ID in the correct active canonical contour without raw payload,
independently reconcile revision and all displayed values, and prepare
the private receipt only after exact owner authority; missing/conflicting
is HOLD. Then review deployment/channel and actual independent AMC entry
point. No market completeness, current status, legal eligibility or
procurement decision is inferred. Synthetic tests use a distinct fabricated
notice number, existing test-only tenant/SQL fixture and saved synthetic
XML, no data from actual owner or provider.

### Exact archived singleton canonical lookup/create-once — SOURCE only

Existing `ProcurementTender` is the only target. Internal
`observe_archived_eis_singleton` accepts separately authorized immutable
server pins (no route), with exact LOOKUP or CREATE_ONCE operation, owner
principal and legal acknowledgment, one held notice number/version and
existing source custody hashes. Reuses the exact singleton archived original
proof above; no provider access, new table, Deal, source collector, grant
writer, lifecycle/lot, or current legal status claim. Receipt purpose and
genuine owner/IA/source references still require separately accepted server
configuration; no live permission is created here.

Exact bounded identity census (max two rows, metadata/scalar provenance only)
checks existing source/external ID or registry collisions. Existing row never
updates, even if source metadata differs; return MISSING, CONFLICT,
EXISTING_UNVERIFIED or EXACT_EXISTING with exact admitted projection digest.
CREATE_ONCE permits one ORM insert through existing repository only from
MISSING, in a fresh transaction with repeat authority/source/collision
validation and readback before commit; source+external ID unique constraint
is the same-source final collision guard; no automatic retry/upsert. Keep
unknown metadata/lot fields absent; exact archived notice and grant reference
hashes separate from legacy content hash. Precision loss or inconsistent
projection aborts. Existing cross-source corpus identity/revision admission
remains outside this singleton; must qualify actual PG transaction isolation,
concurrent writer boundary (including cross-source rows), authority,
recoverable prewrite evidence, and independent postcommit lookup before
production acceptance. Historical 0372200119126000028 v1 remains a candidate,
not an admitted actual UUID or write. Do not overwrite any newer/current row
with archived metadata; discrepancies are HOLD and require independent reconciliation.

The current LOOKUP authorization must explicitly pin the prior CREATE_ONCE
authority receipt SHA (and its independently verified genuine references);
server supplies those exact preserved bytes in
`EIS-SINGLETON-CREATE-AUTHORITY.private.json`. No prior pin means
EXISTING_UNVERIFIED, not an exact historical authority claim. The prior receipt
scope, purpose, identity, source evidence and owner/IA hashes must match the
stored provenance; a new LOOKUP decision may differ from the older CREATE
decision. CREATE replay only accepts its exact same grant. Publication date,
exact JSON false for live-status confirmation, and integer source edition
must agree too. SQLite authority fixtures with unzoned timestamps retain
unknown; a known timestamp lost by storage is HOLD, not guessed UTC.
