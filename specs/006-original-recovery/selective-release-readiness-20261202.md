# SPEC006 selective release readiness — preparation only

PR769 exact 8c17375aca37f2b55c8d9925b6aef0ad5450a955 CI10/10, run46876987920 mirror46876979267, draft mergeable. Independent rereview still pending. Source merge and runtime admission are separate decisions.

Active 0ef564b5577b170037683c4aefc2710febae3e9a; proposed combined 806f57a6adc7aaa99bd7f19f618ae7e3571be0ed, tree dee5348e48d7dccd44a2bb98ec80031b3b362d1f, diff SHA256 1e5c2137b03f108584684a2324dbbf4b2cd7c07994b8410ef1104950c42846eb. Eight-file scope:
```
M	scripts/ops/recover_daily_analysis.py
A	scripts/ops/reviewed_analysis_retry.py
M	src/modules/daily_tender_run/manager_synthesis.py
A	src/shared/llm/local_wake.py
M	src/tender_research/rag/llm.py
M	tests/test_daily_analysis_recovery.py
A	tests/test_local_llm_wake.py
A	tests/test_reviewed_analysis_retry.py
```

No dependency lock, migration or model configuration change. Preserve original GGUF on ArvectumSSD and sleep120. Existing operator main requires exact active release source/venv and --confirm-release, so worktree execution or monkeypatching this gate is not an allowed runtime path.

Use prior 27 Nov rollout evidence /Users/master/ArvectumSafe/runtime-releases/ta-eis-coverage-20261127-0ef564b5 as reference, NOT as executable authority or blindly reused plan. After exact independent GO, prepare isolated immutable release and venv on ArvectumSSD, verify dependency lock and exact source, rebind existing workspace source-access admission only with unchanged twelve authorized deal IDs/database binding/schema128 and unchanged DP ec6cac92. Freeze new launcher/preflight and rollback hashes; verify actual runtime configuration and all required gates. Obtain exact owner maintenance approval before changing active release or launchers. Quiescent daily/research workers, existing common leases and no established backend clients, fresh resource admission and PITR/prewrite evidence required. Activate only exact candidate through existing governed backend and daily launcher path; verify active marker, new PID, venv/source, health200, protected docs/openapi401, workspace admission and daily preflight exact pin; verify DP unaffected. Rollback exact prior launcher bytes/release if acceptance fails. No broad main rollout, DB schema change, DP/LLM restart or model copy.

After activation, bounded approved synthetic wake/reconnect validation and current exact read-only report plan; retain original failed journal and independent no-write evidence. Present new receipt SHA and explicit one-attempt approval before retry. No blind retry and no deletion of old evidence. AC03 remains open. Current status HOLD: no independent rereview verdict, no prepared release or runtime admission/owner approval. This document is an author readiness checklist, not a release artifact or acceptance claim.
