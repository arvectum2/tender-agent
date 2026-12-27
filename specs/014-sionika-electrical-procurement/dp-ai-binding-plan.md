# TA-014-T07 — offline DP/AI binding plan

**PREPARATION ONLY / OPEN.** No existing admission guard, SQL, DP service,
decoder, model, scheduler or source has been changed or called. Prerequisites
T04–T06, actual source-specific acquisition and authenticated extraction
remain open. This plan does not claim T07/T08 acceptance.

## Existing seams, not another analysis engine

| Canonical implementation | Reuse and boundary |
|---|---|
| [Commercial document acquisition](../../scripts/research/commercial_document_acquisition.py) and [technical evidence harness](../../scripts/research/run_technical_evidence.py) | Existing GPB/SIBUR source-specific custody and exact saved originals; the isolated GPB decoder remains a limited LAB. Lexical matches and partial extracts do not prove packet completion. |
| [Generic document processing](../../src/shared/document_processing.py) and [Tender Research DP integration](../../src/tender_research/rag/data_platform.py) | Existing byte/content URI, document/chunk/resource provenance, isolated per-document member receipts, extraction/truncation/OCR metadata, collection revisions, retrieval and index. Preserve missing member/page and optional signature dispositions; never equate chunks >0 with complete packet. The projector/indexer expects Tender Research document identity; do not refactor that identity before shared source admissions are accepted. |
| [Existing EIS prepare verifier](../../scripts/procurement_llm/prepare_eis_original_documents.py), `verify_registered_exact_source_set`, `index_existing_source_set` | Model for exact original manifest, selected source revision, every required document hash, safe registered original/index reconciliation; EIS-specific source IDs/paths/schema must not be reused for commercial rows. |
| [Existing analysis queue](../../scripts/procurement_llm/analysis_queue_worker.py), `readiness`, `analyse_one`, `_real_success`, `append_source_link` | Current admission explicitly requires EIS source, exact numeric EIS reference and 44-FZ prepared original. Then checks original archive SHA against indexed Tender, chunk count, DP collection resources/embeddings and local model. Preserve this entire existing 44 lane. Commercial/223 must have their own exact admitted preparation, not pretend to be EIS, or relax readiness. |
| [Existing analysis service](../../src/tender_research/rag/analysis_service.py), [local model interface](../../src/tender_research/rag/llm.py) | Reuse context/retrieval/prompt/section/report machinery through approved source-aware contract. Current public entry `analyze_tender(registry_number,...)` is registry/TenderRepository scoped; cannot assume a commercial ID resolves safely. Keep model results grounded in exact document/chunk evidence and numeric claim guard. |
| [RI223 document dossier](../../src/tender_research/rag/ri223_document_dossier.py) | Separate law-specific source review uses XML observation, registry/section/chunk/source references; retain unresolved lot/applicability, do not label commercial procurement 223 or legal GO by analogy. |

## Proposed binding sequence, before actual operation

1. Once shared T03/T05 and T04/T05/T06 are accepted, select **one** existing
   authorized historical notice/lot with exact authority/namespace/native ID,
   lot/revision evidence, original notice hash, observation scope and source
   receipt. Verify no later revision replaces it for that historical exercise.
   No provider lookup by implication; keep historical/current distinct.
2. Authenticate inventory and immutable original bytes for every advertised
   material item, including in-card requirements/positions, source-bound
   revisions and safe decoder receipts. Preserve all three inventory/original
   /required-packet flags plus acquisition/extraction denominators. Missing
   optional original remains visible; any missing material, unresolved OCR,
   partial/truncated member or qualification source yields REVIEW only.
   Bind exact per-position locator, original/derived/document hash and parser
   revision. Title-stage T04 relevance never substitutes positions.
3. Use source-specific preparation metadata explicitly distinct from EIS44.
   Reuse existing shared processor/DP primitive and validate accepted
   document/content URI per original/member/derived receipt. Bind collection
   identity and revision to source key+lot+packet hash and profile, exact
   resource/chunk/document hashes and verified index count reconciliation.
   Do not reuse another tenant's collection or create a fake EIS number.
   Parent/child docs and revisions do not silently alias. Any actual local
   registration/index mutation is a separate approved reversible operation.
4. After exact prepare/admission/configuration proof, choose one local-model
   run via existing source-aware context/section machinery; only approved
   local endpoints, zero additional paid spend, no new provider data or
   external model transmission. Packet, profile/rule revision, model/
   prompt version and analysis purpose form immutable run-intent identity.
   One run per exact intent with durable completed/unknown state; no retry
   or duplicate model invocation after an uncertain execution. Preserve
   existing successful EIS44 path and scheduler, no second source writer.
5. Require actual saved completed run, verified model invocation count >0,
   cited source/chunk/section evidence, complete required packet, exact
   report hash + private custody and no run errors, as stronger source-
   specific acceptance analogous to `_real_success`. Record exact run/packet
   binding, quality/review state; do not promote to human verification,
   learning gold, legal approval or bid. Recommendation remains
   REVIEW / NOT_RECOMMENDED / RECOMMENDED_FOR_OWNER_REVIEW only, according
   to separately confirmed product and qualification policy.

## Independent first exercise

Before any live or historical model run, review an exact held source
packet with adversarial wrong-lot/new-revision/wrong-doc SHA, duplicate or
foreign collection, missing required original, incomplete optional original,
unknown denominator, unreadable/truncated/OCR issue and mixed title-only
scope. Confirm existing EIS44 worker still rejects unprepared source,
and absent source-specific preparation never reaches a model. Run one
approved historical complete packet only when real originals and accepted
source evidence exist; compare actual cited positions/requirements and
private result receipt, not generated answers alone. If no authorized
complete historical packet exists, HOLD that specific lane and report gap.

Existing SIBUR V3 14-row title shortlist is preserved as scoped discovery,
not a complete document/analysis packet. Existing GEH capture is not
confirmed ingest. No new commercial AI result or T07/T08 task closure here.
