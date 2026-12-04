# GEH technical evidence recurrence candidate — 28 November 2026

Design only, not installed or authorized. Existing technical GPB LaunchAgent has RunAtLoad=true, no interval/calendar, KeepAlive=false. Proposed daily window 14:00 host local, maximum one batch of 10 new references; not an Owner decision. Existing fresh cycle 05:15, commercial watch 06:20 and DTR 08:00 must not be disrupted.

- Integrate existing source-specific executor admission, trusted fresh normal governor telemetry and cooperation locks. Fail closed if admission or absence of conflicting active work is unproved. Replacement-only rollout admission is not compute admission.
- Pin verified research source, interpreter, internal APFS data root and exact rollback configuration. Preserve STOP, original SHA, receipt identity, file limits, access-error stops, worker lock and disk guard. Use stronger existing resource limits. No new DB access or permission changes.
- Do not schedule old worker directly. RunAtLoad=false in future recurring candidate. First bounded run and activation require explicit Owner approval. Denied admission or lock conflict is a skip, not a retry loop.
- Failed historical attempts are included in seen set. Do not remove or rewrite receipts; separately reconcile exact immutable reference and terminal error before any new reviewed attempt. No blind replay.
- Record UTC start/end, source pin, admission, selected/attempted/captured/failed counts, original SHA verification, extraction counts, stop reason and elapsed time. No raw URLs, UIDs or document contents. Exit 0 alone is insufficient.
- Before future activation snapshot original plist/hash, validate candidate using plutil, verify one label and no active worker. Restore exact original on verification failure. No unrelated restart. Verify first normal receipt. Existing hourly Watchdog stays single.

Policies: TA_RESOURCE_ADMISSION_POLICY_2026-11-25.md and TA_DTR_RESOURCE_ADMISSION_2026-11-24.md. Checkpoint TA-GEH-IMPORTER-REPAIR-20261127.

## Executable candidate (not installed)

Code `703fc4ee`: `scripts/ops/geh_technical_recurrence.py`. Reuse strict normal/10 governor gate, existing nonblocking locks, inherited descriptors, exact pinned research source `e7a7679c`, worker's own lock, 10-attempt limit, 900-second maximum child lifetime, append-only receipts and persistent reconciliation marker. Default invocation only reads preflight. Successful receipt blocks another batch the same local day. Timeout targets only newly spawned child group; unverified operation retains marker. No automatic retries. Existing worker retains its original source validation and lexical review limits. Before installation exclude independent legacy invocation; live lock behavior, full worker and duration are not yet accepted.

Actual storage alias resolves to `/Volumes/ArvectumSSD/Arvectum/storage/tender-agent-safe-20261115/ta-source-discovery-20261114`, not the previously proposed internal root. Pin both alias and exact target; no relocation or weakened path checks. Existing receipt inventory 750 unique, 104 captured, 646 review, finished. Actual preflight refused admission with governor reduced/3. No runtime writes, no lock acquisition on actual preflight, no schedule change. Existing plist SHA256 `dfbe5c3e9ef4db89778a4d6399bb8567fe978cbc152007b1f79e055aa8d8f867`. Candidate plist generated for exact code commit in disposable directory, plutil PASS, SHA256 `9fb31266d61cd64bb0587cc70bb472a0716adfac9fa1325b8fc8ef26444a047a`; regenerate for exact approved immutable checkout.

60 focused tests PASS, including actual child lock inheritance on disposable file, denied admission, unsafe alias, busy lock, repeat same day, historical mutation, access stop, uncertain state and plist shape. First production execution, exact rollback and recurring activation remain separately gated.
