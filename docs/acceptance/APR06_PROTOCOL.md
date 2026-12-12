# APR-06 — Commercial Acceptance Protocol

**Status: IN PROGRESS; no commercial acceptance has been earned.**

Canonical roadmap gate: 20–30 *real* Russian procurements processed through the full workflow, with measured operator usefulness and every confirmed defect recorded as a regression. Current pool contains 28 **candidates** (20 notices under 44-FZ, 8 under 223-FZ). Sources are public aggregator listings, not verified EIS attachments. Sampled labels may be outdated or duplicated. A candidate cannot count as an accepted result.

## Data and trust boundaries

Candidate file: docs/acceptance/apr06_candidate_pool_2026-10-09.json. Source listing URL, proposed subject and law are hints. For each case verify true notice number, law, procedure, revision, status, official EIS URL, and SHA-256 of downloaded notice plus at least one attachment. Reject deduplicated near-identical lots, unsupported 223-FZ procedures, unavailable documentation, and factual mismatches. Store verified content outside Git; do not invent a checksum, human review or legal status. Only 20–30 independently verified real cases can be frozen.

Threshold file: docs/acceptance/apr06_thresholds_proposed.json. Engineering **proposal only**, not approved by owner. Seven proposed limits are P90 time to human decision at most 45 min; manual correction rate at most 15%; verified citation coverage at least 90%; unknown/unsupported fact rate at most 35%; zero missed human-confirmed blockers; zero opposite false GO/NO_GO decisions; and package rework at most 25%. Before actual commercial acceptance, the owner must approve the metric definitions and targets in an attributed decision record.

## Running safely

Validate candidate format; performs no network or changes:

    python -m src.modules.commercial_acceptance.acceptance validate --manifest docs/acceptance/apr06_candidate_pool_2026-10-09.json

Probe plan without public EIS access, mutations or bids:

    uv run python scripts/acceptance/run_apr06_probes.py --manifest docs/acceptance/apr06_candidate_pool_2026-10-09.json --output-dir /external/apr06/probes --max-cases 5

Read-only EIS getDocsIP for at most one 44-FZ case after Mac mini access is restored:

    uv run python scripts/acceptance/run_apr06_probes.py --manifest docs/acceptance/apr06_candidate_pool_2026-10-09.json --output-dir /external/apr06/probes --max-cases 1 --execute-readonly

Existing EIS SOAP and tender-agent analysis services are reused. An immutable per-case source.json is saved before an immutable analysis.json; interrupted processing can resume the same run ID rather than creating duplicates. A 223-FZ case explicitly returns UNSUPPORTED_223FZ_SOAP_ROUTING, never silently uses a 44-FZ adapter. Probe artifacts are NOT EIS verification or a human commercial decision. Do not log payment secrets, customer PII or private tender documents.

To freeze, first create a separate fully verified manifest (a copy of candidates with real official EIS URL, notice SHA-256, downloaded attachment SHA-256 and verification time for each case), then run:

    python -m src.modules.commercial_acceptance.acceptance freeze --manifest /external/apr06/verified.json --frozen-at 2026-10-09T12:00:00+03:00 --output /external/apr06/frozen.json

The date above illustrates required ISO8601 format, not actual evidence. An unverified candidate, already frozen corpus, tampered SHA, unsupported law, duplicate record or existing output file is a hard error.

## Versioned evidence contract (v2)
Existing v1 manifests and observations remain archival; never rewrite or silently upgrade them. For current scoring, create a new independently verified `apr06-corpus-v2` manifest with the existing notice and ordered attachment digests plus `verification.notice_revision` (positive decimal string; convert the independently validated official numeric revision to its canonical decimal string, never guess or default it) and `verification.source_receipt_sha256` (lowercase SHA-256 of the external source receipt). Freeze with the existing no-overwrite command. The receipt, original files, exact official revision and completeness must be checked independently; digest strings alone do not authenticate them.

For each new `apr06-observation-v2`, bind `source_manifest_sha256` to SHA-256 of the entire frozen manifest (including freeze metadata), and `case_sha256` to the complete case, including its verification fields. These are SHA-256 of canonical JSON (UTF-8, sorted keys, compact separators, Unicode not escaped), not the raw file SHA. Retain the earlier name `source_manifest_sha256` but its v2 meaning is different from v1. Include `run_receipt` with exactly the fields: schema_version=apr06-run-receipt-v2, run_id, reg_number, frozen_corpus_sha256, case_sha256, analysis_evidence_ref, analysis_sha256 (digest of actual analysis artifact); bind `run_receipt_sha256` to the canonical receipt. The scorer checks declared consistency, not actual receipt custody, artifact bytes, official origin, human identity or owner authentication. These require independent evidence. Never manufacture a receipt or relabel old v1 reviews. Re-freezing a changed corpus requires new matching evidence; changing any source or freeze identity invalidates old observations for current scoring. Duplicate current run IDs exclude all conflicting observations.

Use `archive-score` (Python API: `score(..., historical=True)`) only for explicitly historical v1 calculations. It returns HISTORICAL_V1_UNATTESTED and zero current eligible cases, with the historical calculation status separate. Current `score` requires v2. Output schema is apr06-report-v2 for both commands; existing artifacts stay unchanged. No automatic migration, no threshold changes.

## Per-case review and metrics

Operator writes /external/apr06/operator-reviewed/REG_NUMBER.json for each **completed** run with schema apr06-observation-v2 and the v2 bindings above:
- reg_number, law, source_manifest_sha256 (whole frozen corpus canonical digest), run_id, workflow_status=completed_with_human_review, started_at and analysis_evidence_ref.
- operator_review: reviewer_id, evidence_ref, decision=GO|NO_GO|DEFER and timezone-aware decided_at. These are attributable actual human events, never generated by the AI.
- suggested_decision: independent AI output GO|NO_GO|DEFER|UNKNOWN.
- claims: each statement carries claim_id, citation_verified from human review, and source_ref when verified.
- reviewed_fields, corrected_fields, required_facts, unsupported_facts; human_confirmed_blockers and reported_blockers.
- application_package: reviewed and required_rework booleans. Lack of an assessed package leaves the rework denominator undefined, not zero.
- confirmed_defects: defect_id, source_ref and summary with confirmed human attribution. A missed blocker must be listed as missed_blocker:BLOCKER_ID; opposite false GO/NO_GO as false_decision. Corrections require a recorded defect explanation.

Metrics are computed on human-reviewed observations only. No valid reviewer, missing attachment hash, no citations, undefined denominator, incomplete package review, duplicate run or evidence mismatch cannot yield ACCEPTED. Every confirmed error is emitted in the report for conversion to permanent regression tests. The acceptance scorer never places bids, signs or charges money.

    python -m src.modules.commercial_acceptance.acceptance score --manifest /external/apr06/frozen.json --thresholds docs/acceptance/apr06_thresholds_proposed.json --observations /external/apr06/operator-reviewed --output /external/apr06/reports/apr06-v2.json

The report includes all seven metric denominators, six count numerators (P90 is a percentile, not a ratio), model and human decision distributions, binary comparable count and coverage against reviewed cases and the full corpus. DEFER/UNKNOWN are not binary comparisons. Zero comparable cases yields null false-decision rate; one correct comparison among many abstentions is not evidence of high decision coverage. Missed blockers is a count, with the number of human-confirmed blocker opportunities shown separately. No new coverage threshold is introduced. Invalid cases remain explicitly listed and never fill denominators.

Current scorer outcomes: INSUFFICIENT_REVIEW_EVIDENCE, PENDING_OWNER_THRESHOLD_APPROVAL, FAILED_ACCEPTANCE, PENDING_EXTERNAL_SOURCE_AND_OWNER_ATTESTATION. Even internally consistent v2 receipts and self-declared approved thresholds cannot produce ACCEPTED or authorize release. Actual independent source, run artifact, human and owner attestation remains mandatory. The score and archive-score CLI exit nonzero (2) even when calculations are complete; inspect the written result. Existing archived reports are not overwritten.

## Historical blockers recorded at initial protocol drafting (October 2026)

- Remote Desktop Commander on Mac mini currently receives macOS Operation not permitted trying to read ArvectumSSD and the Documents checkout. Existing Docker runtime was left running; do not bypass macOS privacy permissions.
- Direct EIS verification, true file hashes, human decisions, 223-FZ read-only adapter and full 20–30 procurement workflow runs have NOT happened.
- Current score: NOT MEASURED. Proposed limits: NOT APPROVED.
- APR-03 Russian VPS activation, public ingress, external payments and ETP/signatures remain separate, explicitly disallowed gates.

Resume from .agent/current-task.yaml. Do not mark APR-06 complete until all 20–30 procurements are genuinely verified, measured and human-reviewed.
