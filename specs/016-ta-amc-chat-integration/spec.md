# Spec016 — TA-AMC-CHAT-INTEGRATION-01
28.12.2026 · priority high · SOURCE DESIGN / execution tracked by evidence, not accepted automatically.

## Goal and architecture
An authorized ordinary ChatGPT conversation (including the procurement project, model-independent when the admitted connector exists) can discover, review and preserve a real procurement in one canonical Tender Agent register; AMC displays it without Excel, manual SQL, repeat technical setup or alternative registry. Chat/authorized agent → admitted ARC typed interface or equivalent existing service → Tender Agent domain service layer → PostgreSQL 19 single canonical store → AMC owner interface; AWM explicit preparation only. ARC transport availability is distinct from authorization and actual domain tool availability. Reuse 129 owner manual register, 130 analysis, Spec015 granular catalog, 013/014 source admission and distinct discovery profiles, 006 originals, existing owner identity, audit, AWM handoff and recovery. Preserve historical rows and other services; any change to protected skills, production, grants or version must follow existing approval. No bidding, provider workaround, automatic win/sign or hidden contract creation.

## Functional requirements
FR01. Read current canonical repository and active release independently; verify actual migration/schema, constraints, grants, service scopes, AMC and handoff. Report observed source/runtime differences separately. No repeated accepted work.
FR02. Typed operations Search/List/Get/Create/Update/Analysis Get/Analysis Update/Analysis Prefill/History/Archive/Restore; use existing domain operations and stable semantics. Server derives owner/organization from authenticated identity; never client grants, SQL or credentials. Type validation, transaction boundaries, duplicate identity authority+namespace+number+qualified lot/manual identity, optimistic revision, deterministic idempotency, audit, safe errors and readback. No permissive upsert on unresolved duplicates.
FR03. Admitted ordinary-chat entry point with bounded tool schema, no arbitrary shell/SQL or general credential exposure. Prefer typed tender_* MCP operations when supported; existing equivalent guarded interface if it has actual ordinary-chat access. Return operation ID, deal ID, current revision(s), outcome, duplicate state, changed fields and bounded safe diagnostic. No experimental interface advertised as live.
FR04. Reuse Spec015 typed fields with per-field evidence, states UNKNOWN/KNOWN/NOT_APPLICABLE/CONFLICT, explicit boolean false, source declaration vs inferred analysis vs owner facts, stable occurrence IDs. All applicable §7 business fields: procurement identity/buyer/law/method/region/ETP/original links/NMC/deadline and period; qualification, licenses/experience/partner/Russian software/onsite/staff/infrastructure/domain/hosting/SLA/backup, security/deposits/payment/acceptance/penalties; economics, recommended vs actual bid, taxes, direct expenses, quantified own labour separately, profit/return; profile fit, recommendation/reason, risk/mitigation, clarification, next action; owner decision/submission, dates/price/result/rank/competitor winner vs own award, contract state/amount/history. Unknown not zero. Model own labour=0 only explicit owner-approved assumption, not actual effort/cost. [v1.2 candidate](contracts/catalog-v12.md) fills typed gaps without changing 145 accepted field definitions or lifecycle authority; no activation before version-aware review.
FR05. Same existing AMC registry and analysis page; created/readback ID is visible; selected fields, statuses, price/economics/filter/sort/search/history, no duplicate and coherent aggregates. Preserve existing owner auth, lifecycle views, source and AWM links. Data freshness, missing/held and current source status remain explicit.
FR06. WON alone does not create active AWM contract nor start monitoring. Preserve existing owner explicit AWM_PREPARE, one stable handoff and no duplicate under replay. No implicit signing or operational site activation.
FR07. [Owner-review Skills proposal](contracts/skill-workflow-proposal.md): find existing card; exact official originals; local analysis; structured typed values; service create/update; committed readback; confirm persistence; report ID/status. EIS→Mac mini→direct original file acquisition→offline analysis. No protected skill change without owner decision.
FR08. One real future-deadline, source-current website-maintenance procurement <=2M RUB, exact original source identity/lot and duplicate check, no fake lifecycle fact, separately authorized current legality and original completeness. One ordinary-chat creation under admitted interface, analysis write/readback, AMC readback, identical create replay proves no duplicate; independent chat review, not terminal-only. If official current access unavailable, preserve candidate evidence and HOLD relevant real acceptance; no CAPTCHA/permission bypass. Additional lifecycle/denied/error cases isolated only.

## Acceptance criteria
- TA-016-AC01: Ordinary ChatGPT chat has the admitted registry interface.
- TA-016-AC02: New procurement created through canonical service without manual SQL.
- TA-016-AC03: Existing procurement found using exact native ID, title/buyer or source link.
- TA-016-AC04: Repeat identical create returns same record, never a duplicate.
- TA-016-AC05: Complete applicable structured analysis preserved, including evidence/unknown; no inflated completion.
- TA-016-AC06: Real new card visible in AMC.
- TA-016-AC07: Changes from ChatGPT visible in AMC through same canonical state.
- TA-016-AC08: Authoritative post-commit readback confirms saved values and revisions.
- TA-016-AC09: Authorization, tenant isolation and action scope proven; denied outsider writes fail closed.
- TA-016-AC10: Audit, idempotency and revision conflicts proven, no hidden replay.
- TA-016-AC11: Existing registry rows preserved; no unintended manual/lifecycle mutation.
- TA-016-AC12: Historical procurement remains accessible and provenance distinct.
- TA-016-AC13: Existing Tender Agent source/analysis/DTR integrations unaffected.
- TA-016-AC14: Existing AWM handoff unaffected; no auto sign, contract or monitor.
- TA-016-AC15: No Excel required for actual routine flow.
- TA-016-AC16: Owner performs no routine manual technical steps (action-specific confirmation remains).
- TA-016-AC17: Real independent ordinary-chat call, canonical committed readback and AMC evidence—not terminal or synthetic alone.
- TA-016-AC18: Documented interface and operations, errors, rollback and authority boundaries.

All 18 criteria remain OPEN until exact evidence and independent acceptance. Local tests, CI, source merges and native isolated witnesses are not proof of ordinary-chat operational access. See plan/tasks for dependency order.
