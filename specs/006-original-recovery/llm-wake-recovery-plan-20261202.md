# SPEC006 bounded LLM wake recovery proposal

Preparation only. No live configuration, journal or service mutation authorized by this document.

## Confirmed failure
At 09:28:33.6182Z on Dec 2, llama-server PID68750 aborted SIGABRT in handle_sleeping_state. Matching log: sleep exit, GGUF open on ArvectumSSD failed twice with Operation not permitted, then server-context.cpp:1166 failed to reload model after sleeping. Launchd restarted PID35650. Exact OS access-policy cause unconfirmed; TCC search did not establish an attributable denial. ARC reading GGUF header now does not establish LaunchAgent wake access.

## Minimal runtime proposal
Keep quality profile and sleep120; change only Gemma -m argument. Current launcher SHA372949611b682db5a058534f296188a3ff99381d9d6d288ed5c17cb5213fba6a, candidate SHA8a060a913299568063a7d0aaa39f43baa18b97286aec637ec9f8a04abce41184, patch SHA348ca8ede649c70acb9d7f8fd524e51f013a50cd4d0184abace75a6b3f554389. bash -n PASS. Proposed internal path /Users/master/ArvectumSafe/model-cache/gemma4-12b-qat-q4.gguf, size7381382048, internal free149GiB. No copy made.

1. After separate approval, verify target on internal APFS, owned nonsymlink private directory, >=25GiB free after copy. Copy regular nonsymlink original once via exclusive temp file; verify source/copy SHA256 and size, fsync and publish atomically. Preserve external original; no permission widening; stop on resource pressure.
2. After maintenance consent, verify exact launcher/plist hashes, quality profile, zero active clients and queued work, governor, no overlapping scheduled work. Preserve exact wrapper bytes for rollback. Atomically change only model path; restart only local.llama-server-8081 through launchd. No TCC reset/FDA, no other model/service/DB restart. Abort if gates fail; rollback exact wrapper and same service if acceptance fails.
3. Bounded synthetic completions, no procurement data: observe two actual idle-to-sleep/wake transitions and successful completions with same PID, no crash, acceptable resource governor, matching model bytes and consumer readiness. No claim of fix until verified.

## Interrupted report
Exact plan d01ec6e456a047b9218cd1a57f5f832777e5ea92c7df9d4fe25e70ba1c546b47 active0ef564b5. Failed job7ca624f8 journal SHA5ba25f932c2919f686dbcf8540c12b43d99bc625a67fbab3e8a594559c9cffa7: admitted, analysis_started, requires_review; no write_admitted/report_persisted. DB zero report/history, DTR FAILED no human decision, index235/235. Existing pending_journal correctly blocks unverified attempts, no explicit retirement command. Preserve bytes; never append fake verified_batch or ad hoc remove/rename/bypass. Independently verify no-write evidence, then design/review narrowly scoped reconciliation operator with durable review receipt and retained journal, exact registry/plan/SHA, same exclusion locks, fail closed on ambiguity/interruption. Separate consent for reconciliation and one retry after wake acceptance. AC03 remains OPEN.

## Independent review scope
AC01/02 documentary/read-only review plus no-write assessment and recovery gates. Check five original identities/bytes and source receipt limits, ten member receipts,235 unique index resources,76 journals, exact model/dimension/chunk hashes, no-write journal/DB/artifacts. Separate AC01/02 verdict from AC03. No live EIS, LLM generation, writes, service changes, retirement or delegation. Distinguish receipt checks from reproduction. No signature authenticity or TCC cause assertion.
