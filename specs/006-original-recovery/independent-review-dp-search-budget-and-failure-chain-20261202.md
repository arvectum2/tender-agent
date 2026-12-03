# SPEC006 independent review: DP cold-wake timeout and second reviewed retry

Prior AC01/AC02 PASS; active exact fd47578c7a97455dfd33c4b47b8f423a1e0637a0. Job71498c9a exited1 before write admission on DP timeout. Current no-write reconciliation is author-only; AC03 OPEN.

Failure receipt SHA256 92a78ab92ca61d5be0465631d046070f9b4a3da9df743ea3e99f44dfd35ce6cf; diagnosis SHA256 4595596c22aa575eb2f0f2060c08a096b27ec59c5d6e59aa6a8c6b544ee5a6b7. Original journal 5ba25f932c2919f686dbcf8540c12b43d99bc625a67fbab3e8a594559c9cffa7; reviewed successor 7b48b48c84d2707910cb49856c938e940f5fa6a6477ac4419d4c7efebfeab361; consumed authority 68bb7dd184929e310eab9aed6738b1e3f74e4aa99fd22497f79df63d8647d3d0. Preserve both journals, marker, proof and receipt. No new receipt staged or approved.

Candidate /Users/master/ArvectumSafe/worktrees/ta-recovery-search-budget-20261202, exact 52ad2e9a626a4a7b6d881fa2c7a843b1d64edf5a, tree 369d38323870477391ee9d1aa2830e4386f0eb82, base fd47578c7a97455dfd33c4b47b8f423a1e0637a0, binary diff SHA256 a70d7ed108a2baa435f2f0b0d2d31726a0676fb34d79d4279f4cabfeb68694a5, six files. Offline125/125 PASS, lint and diff checks pass, inherited warnings. Source only, not merged or active. Actual prior-chain structural/hash-only check PASS, no journal/receipt/marker created.

## Independent decisions

1. Reconcile both failures: actual journals, prior receipt/proof/marker hashes, original five files/projections, frozen235 unique chunks, complete DP, native read-only plan e4e6e5fb9420ab5dcccd9717acc1d1780815931a163b08ed654057017a77c43c; no report/history/active analysis/human decision. Confirm/reject NO_WRITE_CONFIRMED for both. Do not publish raw data or secret IDs.
2. Diagnose effective TA timeout30 versus embedding log exit-to-init30.304198; wall times estimated from native final log mtime, no correlation ID. Assess scoped120s read-only local recovery budget, unchanged ordinary timeout, no automatic retry/quality downgrade. Per-request socket wait, not a total runtime deadline.
3. Review v2 exact two pre-write failures, prior v1 receipt/hash/proof, predecessor admission, recomputation of both historical scopes, chronology, exact journal/marker inventory, descriptor/fsync consumption, ancestor evidence checks during recording, no next v2 after exhaustion. Inspect tests for stale/tampered/missing evidence, missing owner, partial report/DB states and no reuse. Same-UID deliberate evidence destruction outside trust model. Separate GO/HOLD for timeout and v2. Specify bounded live retrieval acceptance and separate activation/one-attempt owner gates.
4. Preserve AC01/AC02 if verified; AC03 OPEN. No authority granted by review.

Documentary and narrow read-only checks via ARC only. No test execution, live EIS/LLM/DP search, writes, service/GUI actions or delegation. Model stays on ArvectumSSD, sleep unchanged. Return exact SHA and findings/verdicts in chat. Do not repeat unrelated accepted F01-F05.
