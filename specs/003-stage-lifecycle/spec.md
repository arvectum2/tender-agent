# TA-SDD-003 — finite stage lifecycle

Status: in progress; engineering governance overlay, not a replacement for AES-001, Company/OS contracts, approved executor queue or canonical roadmap. Owner direction 30.11.2026. Reuse Spec Kit 1.2.4 integration none.

User outcome: each product track has one bounded current stage or a named dependency; completion is evidenced, reviewed and frozen; next scope is determined from actual needs rather than appended indefinitely.

- LC-AC01: every existing track is mapped to a native spec or bounded candidate stage, original APR/ARV/checkpoint IDs retained. No automatic authority or production access.
- LC-AC02: every new package has spec/plan/tasks, explicit non-goals, fixed acceptance criteria, evidence format, finite sample/window where applicable, and dependency/gate.
- LC-AC03: closing requires criterion-specific receipt with exact source commit, artifact digest, result, verifier/review and decision; missing/unmeasured/UNKNOWN cannot pass a required criterion. A blocked acceptance remains open; no silently weakened criterion.
- LC-AC04: preserve immutable historical scope and original source anchors; roadmap shows only current stage, outcome, blockers and next business decision. One active stage per track; dependent stages wait; shared leases and original approvals remain binding.
- LC-AC05: structural verification and existing criterion checker pass; no synthetic completion of product stages.

Non-goals: new runtime framework, watchdog, change in approval authority, automatic stage promotion, rewriting historical roadmaps or closing existing tasks by document generation.
