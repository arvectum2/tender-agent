# SPEC004 SOAP evidence map — 25 Dec 2026

Source-only reconciliation of existing evidence; not admission, a new collector, or a claim of current live coverage. The authoritative criteria remain [spec.md](../../specs/004-runtime-dtr-acceptance/spec.md), [tasks.md](../../specs/004-runtime-dtr-acceptance/tasks.md), and the [EIS-ACCESS-01 owner overlay](EIS_ACCESS_01_2026-12-08.md).

## Chronology (bounded evidence)

| Date / source | Actual evidence and boundary |
|---|---|
| 23 Jun–11 Jul: 136dd117, 8d82a435, 077b2ef0, 71c2fea0; [integration notes](../product/zakupki_soap_integration.md) | SOAP/getDocsIP adapter and document export pipeline implemented; search remained a separate demo/public HTML operation. Live calibration did not establish comprehensive discovery. |
| 27 Sep: aeac6677, historical BASE-007_REVALIDATION_2026-09-27.md | Basic SOAP code and mocked tests revalidated; current attributable live smoke and operational runbook still missing. |
| 8 Oct: 4805b5e5 / PR227; [APR02 RI223 evidence](../223fz/APR02_RI223_SOAP_VERIFIED_2026-10-08.md) | Six regional/date ZIP archives, 590 XML entries, four exact 223-FZ notices with 10/10 attachment files. 14 focused tests passed. Not national coverage, revision or full lifecycle acceptance. |
| 10–12 Oct: f5f3f1a8 / PR297; [direct transport](../operations/EIS_DIRECT_SOAP_TRANSPORT_2026-10-10.md), [binary boundary](../acceptance/TDP_SOAP_BINARY_DOWNLOAD_BOUNDARY_2026-10-12.md) | Verified portal TLS is not SOAP availability. 17 official SOAP ZIPs of 20 cases, 96 XML originals matched, three no_data. Original file transport is distinct; HTTP404/429 and unavailable files cannot be labelled received. |
| 13–18 Oct: d073c9bb, ccb40b0d, 7d4ed383; [official archive capture](PROCUREMENT_LLM_OFFICIAL_EIS_SOAP_ARCHIVE_CAPTURE_2026-10-18.md) | False-empty price inquiry cases reconciled against first-party evidence; three exact historical ZIP originals verified and captured. Frozen replay produced no new archives. Not new procurement discovery. |
| 25–26 Oct: 91994beb / PR503, b2f0ce40; [post-maintenance evidence](../market_intelligence/EIS_SOAP_POST_MAINTENANCE_VERIFIED_20261025.md) and historical MI-013 checkpoint | 10 bounded region/day/law slices, 49 SHA-verified ZIP, 4,440 XML. Later checkpoint 43/4,388 verified source-days, two incomplete, 144 verified ZIP and 12,088 XML. XML records are not unique procurement projects; no current or national completeness inference. |
| 27 Nov: 0ef564b5 / PR762; TA-EIS-COVERAGE-20261127 checkpoint | Two actual PRIZ/RI223 archive links, 112 focused tests, protected CI9/9, deployed then with dual profiles; bounded public search readout 44-FZ empty, 223-FZ one card. These are not full SOAP discovery or legally qualified selection results. |
| 29 Nov–3 Dec: [progress](../../specs/004-runtime-dtr-acceptance/progress-20261201.md), [tasks](../../specs/004-runtime-dtr-acceptance/tasks.md) | 29 Nov–1 Dec DTR 44-FZ counts 28/4/32 (0 failed); 223-FZ 5/4/9 (1/3/5 failed originals, SOAP not_found and public detail parse_error). 3 Dec 44-FZ 19 manager-ready/1 failed; 223-FZ 0/3 analysed and three source failures. |
| 7–9 Dec: e66e6228 / PR778, 4acf663c / PR781 merge11717394, PR782 merge09aac587; [owner overlay](EIS_ACCESS_01_2026-12-08.md) | Both bounded 7 Dec live cells HOLD, no verified archives/receipts: UNKNOWN and LISTING_BUDGET, not NO_DATA. Existing SOAP First made P0; native collector and access metrics merged; incomplete-discovery access HOLD preserved. Offline code acceptance is not operational activation. |
| 24 Dec: 47dcd3e6 / PR793 | Generic masked discovery category diagnostic merged; active older product still runs public HTML discovery. Both observed daily profiles were COMPLETED_WITH_ERRORS, zero discovered, discovery_incomplete=1. No current successful selection; zero is not evidence of absence. |

## Continue existing components, not a rewrite

- Existing product source: `src/modules/daily_tender_run/soap_discovery/`, `scripts/run_soap_discovery_preview.py`, `scripts/diagnostics/eis_native_soap_metrics.py` and existing source-adapter contract [TA_SOURCE_ADAPTER_CONTRACT_20261120.md](TA_SOURCE_ADAPTER_CONTRACT_20261120.md).
- Existing DTR entry: `src/modules/daily_tender_run/service.py::_discover`; this uses public HTML discovery, not the native archive collector. Source-level SOAP availability does not establish that this runtime calls it.
- All T01–04/AC01–03 remain open: exact runtime/resource/admission evidence; three consecutive natural dual-profile cycles with attributable complete/error receipts; seven UTC days of search/ingest metric evidence (existing thresholds and denominator). Current source/operational coverage and valid runtime admission remain unconfirmed. Never infer NO_DATA from HOLD, rate limit, missing receipt or incomplete listing.
- Existing aggregate report seam: `scripts/ops/read_daily_tender_status.py::make_snapshot`; profile/status/time/count/error presence independent, no raw report fields. A dashboard may display admitted masked historical receipts and explicitly verified public cards; successful empty and incomplete/error are different. Historical/manual cards must not masquerade as current automated output.

Re-use and update these references as new independently accepted receipts arrive. No scope, authorization, credentials, live collection, service, schedule, or production change is implied by this document.

## Operator readback of typed discovery holds

When the established public-search adapter records a valid typed search hold,
DTR now gives its existing masked summary the form
`discovery_incomplete:access_hold:v1:<channel>:<reason>`. Only the verified
channel and an allowlisted category are visible, e.g. `public_http:http_429`.
A malformed or legacy observation stays `discovery_incomplete:details_redacted`;
no body fingerprint, time, URL, query, token, or raw exception is disclosed.
This does not change fallback, retries, acquisition, or which results are
actionable. Old installed releases without typed observations cannot recover a
historical cause. A hold remains incomplete, not proof of zero procurements.

## Scoped DTR profile readback from verified SOAP evidence

Use the existing bounded runner in read-only mode:
`python scripts/run_soap_discovery_preview.py --store-root ROOT --plan-sha256 SHA --screen-plan`.
This projects the pinned finite source plan through the existing DTR profile
screeners, independently for 44-FZ and 223-FZ. It records receipt identities,
does not disclose rows, and does not start DTR, request SOAP, mutate a database
or accept an acquisition flag. Observed counts refer only to fully verified
planned cells for that profile. If the profile is not covered, incomplete,
unresolved, or awaits a closed day, counts remain absent (JSON null). Even an
observed profile scope is not all-market coverage, provisional eligibility,
or proof all cancellation events were seen.
