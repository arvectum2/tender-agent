# Tender Agent — dated execution evidence

Canonical scope remains in [MASTER_ROADMAP.md](MASTER_ROADMAP.md). This is an operational snapshot, not a change of acceptance criteria or execution authority.

## 28.11.2026 — DTR dual-profile and 223-FZ source routing (candidate)

- First scheduled DTR after dual-profile activation: 44-FZ 52 candidates / 12 manager-ready / 40 screened / 0 current failures; 223-FZ 13 / 8 screened / 5 failures. Read-only DB confirmed all five failed at zero attachments and selected signature-modal pages; SOAP not_found. Candidate PR #765 resolves exact official number/GUID to the documents route, keeps explicit revision review, rejects unsafe links and ambiguous revisions, and prevents hard recommendations on review-only evidence.
- Actual candidate read-only public EIS verification: 5/5 pages, 14 document references, all five require revision review. No binary acquisition/indexing, no historical replay, no production change. Local targeted 113 PASS, Ruff PASS; exact successor protected CI/review pending. Checkpoint `TA-DTR-DUAL-PROFILE-DIAGNOSTICS-20261128`.
- GEH normal admission passed 388 source rows / 225 inserts, total 29411; technical worker last receipt still 25 Nov (104 captured, 2 extracted / 102 partial review). No recurring LaunchAgent trigger observed; separate execution/schedule and new receipt remain open. No auto-activation.


## Follow-up verification

- Canonical roadmap restored byte-for-byte after criterion-review failure; structural check and 8 tests pass. No criterion changed.
- Isolated probe 32616630657: DOC 438272 bytes, SHA256 `8ab9dee31bc8415a0cd6bbd44ad0e8bc3eea2d89fd36caa9514e35b858b3fb3b`, local DP extractor `38322fd5f1cbec2d377c478d9980cae2382366a0` extracted 77738 characters. Temporary original removed. One sample only, not production downloader/index acceptance or verified active revision.
- 51 additional preparation/projection/index receipt/recovery tests pass. No live index write or replay.
- [GEH recurrence candidate](../ops/TA_GEH_TECHNICAL_RECURRENCE_CANDIDATE_20261128.md). Existing hourly Watchdog confirmed, no duplicate.

## Native original integrity follow-up

- Exact predecessor `f6756ed0` CI 10/10, clean merge state; Draft, no merge. Follow-up `20ee23bf` adds restricted public-review download guard and fixes artifact regime. Unsupported formats require review before network.
- Real isolated 32616625021: 2/2 originals downloaded by native Tender Research with matching SHA; DOCX and DOC extracted 133845 chars, 103 offline chunks. SOAP stubbed to recorded not_found; SQLite memory, disposable files, no live index. 32616627352: 7z requires review; no auto extraction. Other two cases' binaries untested.
- 192 targeted tests pass; Ruff on guard/provider and changed tests passes, pipeline.py retains 22 unchanged baseline findings. Criterion check passes. Exact successor CI pending.

## Bounded archive and remaining Office evidence

- Exact predecessor `409fa506` CI 10/10, Draft CLEAN. New code `3ac56e61` reuses the native RAR reader and GEH streaming pattern for explicit review-only 7z; streaming cap before allocation, bounded size, signature, timeouts, unsafe path and normalized duplicate refusal. 213 focused tests pass; Ruff on four changed files, structural criterion and diff check pass. No automatic 7z ingestion.
- 32616627352 archive SHA256 `c97279a75ba7db41feaba79c145c17a4a85df330928c4eba18954f3a517dd8eb`, 672946 bytes, 9 streamed members / 747793 bytes. First three DOCX SHA256 `7100de6608cf48dce2e58e268c5ea9f0d848ef88b9a645240a5fcab85ddec555`, `e3de5a94e2aa19795b3185756e6d43d6b5eb70016a6e3435ee9ac06401fc6b6f`, `a1c197d1bc595954234cdd28754dff218ea778d021a8ba7f34cf72972f0b1133`; 223349 chars, 173 offline chunks. Six members not text-extracted.
- 32616630166 native isolated pipeline three source originals (DOC, XLS, DOCX), 23237 chars, 19 offline chunks. SHA256 and bytes below.
- 32616626565 direct guarded reads across two observations: seven distinct SHA256, 327392 chars, 254 offline chunks. Same observed count and format ordering, but no persisted UID manifest across observations. Not a claim of immutable whole inventory or active revision.

| Notice | Format | Bytes | SHA256 | Text chars | Offline chunks |
|---|---|---:|---|---:|---:|
|32616630166|DOC|121856|8fa2c51f509394b6da4023d37ef3e5c22a313308ed09b7143c99510fcf38f187|19004|15|
|32616630166|XLS|47616|4a2d43aaceecce79bd61dc1e89725ea9cc32b0cee24ed7459d434ea2c1822315|2400|2|
|32616630166|DOCX|19986|7417a613e300f1d2b7eefccad1faed66c4271b977cfdc00fd020db4f46c376d6|1833|2|
|32616626565|DOCX|195210|42a031627dec4ee38cee0b94a139c4d88db116d0ed3ea54e010afc8a568e7bb3|77471|60|
|32616626565|DOCX|198196|d97d19b21578a89966a9c68017eafb97cb8e7a55fcf4b6beadb16ae7d1b4a23a|77508|60|
|32616626565|DOCX|595559|56dec901d586471a4790a4d69ff81087c0ea13e39bf6216c950280c69da95ff5|113304|88|
|32616626565|XLSX|82740|56a5d2914cab27e2647416f3d162e827beaff5f2a67b8a24c07e5dd8bb8ab369|1518|1|
|32616626565|DOCX|89023|aac7890ad0f1cee498ea16248eb75836990eff678c17f6b06148d332f3aa4921|1872|2|
|32616626565|DOCX|237109|a169a64e4707634929bd735161148450f94ca7294da89a332dd530d4cea59aea|15412|12|
|32616626565|DOCX|134170|8af4ae865a097e271153b7d5402a7bc2ca661c9c6acc9786cfefd8584a791d9a|40307|31|

Total historical isolated checks: 14 outer objects captured (13 Office documents and one archive), 13 Office texts plus three archive member texts, 549 observed offline chunks (one earlier DOC had no chunk count). All temporary originals removed. No live index, no live replay or production acceptance.

## Explicit review registration

- Previous archive receipt `2026-11-28-223-7z-review-evidence.json` records all 9 extracted members, 399627 chars and 310 offline chunks from exact archive SHA; active revision and live index unverified.
- `7612a47d` and checkpoint `fc8121b5` published. `6b7b3ad8` + lint correction `00d92dc2` add explicit `TenderResearchPipeline.register_public_223_archive_review`, using retained verified notice artifact, exact parent source identity, expected archive digest and storage admission. Persisted as `public_223_archive_review` raw artifact, all member identities remain NEEDS_REVIEW, index_authorized false. No searchable documents/chunks or DP calls. Metadata inventory only, originals not retained by registration. Normal ingestion unchanged, no API exposure.
- 238 targeted tests passed; 25 archive review tests rerun after import formatting correction; 22 baseline pipeline lint findings unchanged, new files Ruff PASS. Structural criterion and YAML checks PASS. Successor exact CI and release remain pending.

## GEH retained evidence audit and offline reprojection

PR765 predecessor 7a4529a6 CI 10/10 PASS. 104 originals: 2 DOCX extracted, 99 ZIP partial, 3 PDF no text. Of 301 generic unsupported/oversized member reasons all were within 25 MiB, including 130 DOC, 108 PDF and 37 XLS now supported in newer extractor, plus 24 nested archives and two JPG. Three XLSX limits separate. No new acquisition; 591 RemoteDisconnected and 55 ValueError capture failures remain distinct. Dedicated research candidate 6cc3338b, 24 tests PASS. Two small actual ZIPs reprojected with exact SHA and unchanged original/receipt/prior evidence: 1 to 4 aggregate parts, 2260 to 8635 chars, 3 to 0 review flags, both extracted; zero lexical hits. Full corpus not reprocessed and no live evidence updated. See GEH checkpoint for exact hashes. Normal/10 admission and separately approved activation still required for recurrence; staged offline corpus runner not yet implemented.

## Staged offline reprojection candidate

Research branch 7873b1fb: read-only plan and nested ZIP review, 35 tests PASS. Exact plan SHA 81d7dfb35bd44f00ebe5da7ad041e0856ed300d0b59338b3bc33df15031de521 for 104 retained originals, 29 small, 49 larger, 10 nested ZIP, 9 nested RAR/7z, 3 PDF review, four excluded. Metadata-only, no content re-extraction or SHA validation of all original bytes. Nested ZIP chain, path/special-file/duplicate/depth/entry/expansion guards; external nested archives not admitted. Host candidate cdc91d71: exact source/plan, normal governor, existing cooperation and worker leases, max three small packages (5 entries/1 MiB each), 30s child deadline, separate output root, unresolved stage and repeat guards. 73 focused tests PASS. Actual read-only admission denied exit 75; no output root provisioning, stage run, schedule, historical acquisition replay or live evidence changes.

## First bounded stage attempt and OCR candidate

Owner approved first three offline archives. Exact plan and fresh normal/10 preflight passed, private review root provisioned mode 0700; SIBUR executor lease refused before stage creation. Recheck confirmed busy; zero stages created, no extraction or live write. Separate OCR branch 716c9906 implements single retained direct PDF page review with pinned receipts, 150 dpi/4M pixel and 20-page metadata admission, bounded rendering/TSV, language hashes, geometry/confidence and explicit needs_review. 58 focused tests PASS (mocked OCR only); engine and language availability verified, no actual OCR accuracy claim. No active service, schedule or original evidence change.

## First stage acceptance and OCR execution candidate

Stage GEH-SMALL-20261128-01 actually passed under normal/10 and nine leases. 3 to 6 parts, 6222 to 14711 chars, all three partial to extracted in review only; unchanged original SHA, prior evidence SHA and inventory. Receipt b3103435, no inflight. Remaining 26 small originals; no small XLS candidate. Actual clean bilingual image-only synthetic OCR fixture: 53 chars, CER 0, 8/8 critical terms, no low confidence words. Not a corpus quality estimate. OCR CLI 2a751e66 and host candidate 5067d93f add exact pinned execution and private review-only receipt; 60 research and 80 host tests PASS, Ruff PASS. Current reduced/3 means no additional package or retained OCR execution. Private OCR root not provisioned. Exact proposed scope in GEH checkpoint.
