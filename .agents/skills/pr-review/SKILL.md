---
name: pr-review
description: Review an Arvectum pull request or local diff for bugs, regressions, missing tests, architectural drift, and unsafe control changes. Use for read-only code review; prioritize concrete defects over style.
---

# Pull request review

1. Read the PR goal, changed-file list, and diff before opening unrelated files.
2. Reconstruct the changed behavior and affected public/internal contracts.
3. Inspect nearby callers, schemas, migrations, and tests only where needed to validate a concern.
4. Look for:
   - incorrect logic or edge cases;
   - compatibility and migration defects;
   - missing authorization, validation, redaction, or traceability;
   - external side effects or weakened human-control gates;
   - parser overfitting or fabricated defaults;
   - duplicated business logic and divergence from canonical modules;
   - tests that pass without exercising the changed path.
5. Distinguish blocking defects, non-blocking risks, and optional cleanup.
6. Avoid comments about formatting already enforced by Ruff or other CI.
7. For every finding, cite exact file/line or diff location and explain a realistic failure scenario.
8. Confirm whether the claimed verification matches the change scope.
9. State explicitly when no blocking finding is supported by evidence.

## Review summary

Return findings ordered by severity, then open questions, then a concise verification assessment.
## Independent acceptance via a separate ChatGPT session (candidate)

Use when a stage or safety-sensitive change requires an independent model verdict.
Do not self-certify an author review or treat a new chat as human/organizational independence.

1. Freeze exact candidate/base Git SHA, scope, spec criteria, evidence paths and SHA-256,
   required tests, negative cases, resource admission, and excluded actions in a review request.
   Make the request independently sufficient; include known failures and explicit uncertainty.
2. Check ARC device availability, GUI permission and current screen. Prefer the owner's approved
   free MacBook Air GUI session. Do not interrupt a reserved GUI, unlock a device, bypass TCC,
   change accounts/settings, or fall back to RDC for ordinary review. If GUI is busy or absent,
   record the blocker; keep the review request ready.
3. Obtain explicit scoped owner approval for the concrete GUI actions/parameters and submitted
   review text per ARC tool contract. Create a genuinely separate ChatGPT conversation in the
   appropriate authorized project/session; verify it is a new conversation and the ARC tool is
   available. No credentials, raw customer records, approval tokens, or private screenshots in
   the prompt. Pass only necessary authorized paths, commits, hashes and sanitized facts.
4. Instruct the reviewer: you are not the author; inspect exact source/evidence, reproduce only
   authorized bounded checks, look for counterexamples, separate reproduced observations from
   author assertions, and return findings, criterion PASS/FAIL/UNKNOWN, narrow GO/HOLD,
   residual risks and report location/hash. No merges, production actions or further delegation.
   Apply existing project claims/leases and admission checks before any live reads or tests.
5. Verify submission (new chat, exact request), then record chat identity if available and
   the request SHA in the canonical task checkpoint. Do not infer acceptance from submission,
   prose in the author chat or a partial response. Keep IN PROGRESS/BLOCKED until actual report.
6. Read the separate review report via ARC, verify exact SHA/scope, evidence and reviewer verdict;
   address supported findings, pin a new candidate and request re-review of affected scope.
   Close only when every required criterion passes and applicable independent review is accepted.
   Review GO is not deployment authority. Never promote a protected skill or change schedules
   just because the review passed.

For repeatable skill improvement: first candidate branch only, synthetic negative-case trial,
then independent evaluation and explicit owner promotion decision. Distinguish author self-test,
separate-model review, human acceptance and production activation in all receipts.

### Observed ARC GUI handoff (TA-007 candidate trial, 2026-12-01)

A separate Safari tab on MacBook Air was successfully used for the project review.
ARC screenshots may be scaled relative to the reported logical display; map coordinates
from current screenshot to that display, never reuse fixed screen positions. Verify each
state transition and that the prompt is actually submitted; do not blindly send twice.
After the reviewer finishes, copy only the exact review response using its Copy control.
Validate expected report identity and bounded size before reading the copied text; hash
its exact bytes and verify the same digest when preserving it in the candidate repository.
Keep the original chat intact. The first actual documentary handoff succeeded; this is
operational workflow evidence, not a comparative evaluation or protected skill release.
