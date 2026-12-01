# TA-011 — AI Trading paper validation

Status: candidate; not execution admission. Existing scope: TA-AI-TRADING-SOURCE-DISCOVERY-001; TA_AI_TRADING_SOURCE_REUSE_PAPER_ONLY_20261122.md.

## User outcome
Test economic feasibility offline without real trading.

## Scope and limits
One frozen cohort of ten source-authorized historical cases with contemporaneous inputs and outcome evidence, subject to separate admission.

## Non-goals / dependencies
No live ETP access, bids, supplier contact, inventory purchase, payments or commercial promise.

## Acceptance and Definition of Done
- TA-011-AC01: Freeze ten exact case identities and decision-time sources with rights, SKU, units, availability, delivery and outcome timestamps; missing inputs remain unknown.
- TA-011-AC02: Replay deterministic price/cost/tax/fees/cashflow scenarios; no look-ahead, unknown cases abstain; compare observed outcomes separately from hypothetical wins.
- TA-011-AC03: Independent review verifies all ten receipts and reports coverage, simulated margin and liquidity only for eligible cases; no real earned-margin or market-wide claim.

All required criteria must pass with exact source commit, artifact SHA256, receipt reference, verifier and review decision. A blocked or UNKNOWN required criterion cannot close the stage. Use existing canonical checkpoints and approvals; no new authority. Freeze scope before execution. Record residual demand at closure; create successor only after review.
