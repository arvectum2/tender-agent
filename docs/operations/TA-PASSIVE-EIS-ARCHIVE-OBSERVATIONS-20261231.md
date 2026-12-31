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

## Retained R4 read-only census (2026-12-31)

Exact source adapter commit `21aee2948e3c1febee2758ef1b03637117a17860`
independently source-reviewed GO. Actual read used network- and file-write-denied
sandbox, this staged queue only, and exact receipt and plan hashes. Receipt
`20e6742a2442f100465ab3b54ca48637af8f92c9077c091254bf7936cd17e64e`
remained VERIFIED_DRAFT_NOT_AUTHORIZED. Plan
`a900930b834c5773314e6b8d04a1a443102f7d18e5dca6ad0fcc868783aee005`:
2 closed days, 2 regions, 4 document types = 16 cells.

- VERIFIED 4 cells: 1112 XML notices, all 44-FZ, 1112 unique editions,
  1097 unique procedure IDs (15 additional editions retained).
- PENDING 1 cell: 200 XML in verified archives, **excluded** because the cell
  is incomplete. MISSING 11 cells: no observations. Total receipt documents
  1312 reconciled; no verified-cell record dropped. 223-FZ scope not admitted.
- Price known for all 1112; purchase method, lot, procurement region and current
  legal status unknown for all. Source archive region preserved.
- Result INCOMPLETE_SCOPE, market_complete=false, no conflict encountered.
  Manifest SHA256 `54d348b5e1899bf6ec918864585f00d609a5ac5b8aaf54f3c2a8a4e22b36b0a5`;
  observation chain `92bb5af50de2ac68bbc6cf31bed6f79b4af29da1f3c1d67f1b756b8790bf77c5`.
- Source entire 94-entry file/dir identity census SHA256
  `a8fbe095690947a6e1100cfd370fdd7e8389b1783031331d79805e54d94d9b9c`
  equal before and after. No data change, provider call, registration, grants or DB
  insertion. The first read failed closed on an expectation that all 1312 were
  verified; the next read reconciled the 200 pending-cell records explicitly.
  This is staged archive custody evidence only, not production admission.

## Native XML method channel (2027-01-01)

Schema /2 adds an explicit method provenance field. The existing original-cohort
mapping of verified EF/EZK/EOK type to canonical auction/quotation/open electronic
competition enum was extracted into a shared pure helper and remains unchanged
for the original cohort. The archive adapter uses it only for parsed 44-FZ
Notice objects after FullQueue's verified cell, law/type and exact XML namespace
checks. Cancellation events, unsupported types and any 223-FZ method mapping
remain UNKNOWN. A 223-FZ label already directly supplied by the existing parser
is preserved as a distinct declared-label channel; never reinterpreted as 44-FZ.

The HTML source proof and labels used by catalog_query are untouched. Native
archive method enums are not HTML discovery source evidence and do not add
current legal status, eligibility, procurement region, lot or tenant admission.
The previous /1 receipt above remains exact historical evidence; the /2 wire
manifest incorporates the new field and therefore has a different digest.

### Actual same-stage /2 readback

Exact source commit `ceca006c8ae739ee2b8d95eebe4c93cd1b795638` independently
source-reviewed GO. Network/file-write denied sandbox, no registration, database,
provider or source mutations. Source census, receipt and plan identical to /1.

| Verified 44-FZ XML method (edition count) | Count |
| --- | ---: |
| Electronic auction | 789 |
| Electronic quotations | 204 |
| Open electronic competition | 119 |
| Unclassified | 0 |
| Total | 1112 |

All 1112 method values are provenance EIS_44FZ_VERIFIED_NOTICE_TYPE. Still 1097
unique procedure IDs, 4 VERIFIED/1 PENDING/11 MISSING cells; pending 200 XML
excluded, total source receipt 1312 reconciled. 223-FZ not admitted, current
legal status, lot and procurement region unknown, no current market claim.
Manifest SHA256 `fa4e69afe81c60c1ee0688dfce93bed6933bc7e11fa7d292a087832b963295e8`,
observation chain `43e047cd72c9064166eccac8d993c835dc117fbf33a085203403ef8c81d4bf72`.
All 94 source entries unchanged before/after, exact /1 census SHA256
`a8fbe095690947a6e1100cfd370fdd7e8389b1783031331d79805e54d94d9b9c`.
This remains a staged NOT_AUTHORIZED readback; no production admission.
