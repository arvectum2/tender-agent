# Exact one-listing successor trial, proposal only

Office scope: EIS official source PRIZ / 77 / 29 December 2026 /
epNotificationEF2020, **one** listing POST and stock maximum two
archive GETs subject to the existing shared Governor lower cap.
Window: through 2026-12-30 UTC, before 31 December 03:00 Moscow.
No changes to daily DTR, scheduler, DB schemas, canonical register,
AMC status, or source credentials. Only private new queue archive
material, immutable intent/terminal and one exact trial claim may
be written if independently accepted and explicitly owner-approved.
No production call made by this proposal.

The adapter binds the sealed successor policy and exact plan manifest,
checks the whole 8-cell initial state is MISSING, chooses only the
first exact Moscow EF cell under the same stock worker and resource
guard, rejects a changed/preexisting state, another cell, any retry
path and a closed trial time. Externally accepted successor activation
receipt and separate exact one-listing admission receipt are both
required; the staging process creates neither. A private exclusive
claim is committed before dispatch, never deleted or retried if the
outcome is uncertain. Stock timeout/review/HOLD remains applicable;
success means only the observed finite receipt, not coverage of a
whole day or market.

Trial proposal uses current exact active 41d24ddf native CP315
environment and preexisting mode600 SOAP configuration; metadata
presence is verified without reading credential values. Authentication
cannot be verified absent approved source request. No extra network,
proxy, token change, repeated POST or nationwide enrollment. Do not
start a second launchd job; the old producer remains frozen at its
exact HOLD, common predecessor pilot lock prevents concurrent
dispatch. A full successor schedule is a separate later approval.

### Old Dec28 recovery

The earlier Moscow EZK cell 28 December had two verified archives
and one timed-out archive. The local retry time ceiling has elapsed,
not proof that the provider formally revoked the URL. Do not use the
old URL or rerun the old queue. A separate, non-overlapping proposed
one-cell fresh official listing is region 77, PRIZ, date 28 December,
epNotificationEZK2020, after the first trial is assessed and
separately accepted scope. First request would be listing only
(no archive GET), preserve prior receipts and verified originals,
validate new source listing, compare old and new URL identity
**hashes** without exposing values. No reuse of identical failed URL
nor automatic duplicate download of previously verified archives.
A new approved archive phase would keep both immutable histories,
select only independently verified permitted new references under the
same budget, and never overwrite old partial receipts or assert that
a new edition completed the old observation. Unknown/conflict remains
review. The other historical pending/unstarted cells stay explicitly
unresolved. No executable historical recovery configuration included.

### R2: binding the admission deadline at the actual transport boundary

The R1 source/proposal is superseded for live admission because the
parent-only UTC check did not prevent a delayed child from opening
a provider request after the end of the approved day. R2 passes the
canonical UTC cutoff to the existing child and clips its monotonic
deadline to the remaining UTC window, never renewing it. Continuing
stock admissions check the same intersection, and both streaming
POST and GET check again immediately before opening the HTTP request
after TLS/opener construction, limiting the request timeout to the
remaining seconds. The ordinary stock path is unchanged when no trial
cutoff is supplied. No relaxation of the governor, source pin, stock
budget, prior HOLD, credentials, or one-use claim. Regression tests
use a fake opener: a parent admitted at 23:59:59, then elapsed UTC or
monotonic time during child TLS preparation, must yield zero opens.
A distinct sealed R2 package and renewed exact acceptance are required.

### R3: actual connection boundary, not the SSLContext setup

The R2 source is not a live GO: urllib's open() includes DNS, TCP and
TLS handshake, so a relative timeout and pre-open check alone would
still admit a first HTTP request byte after the approved deadline.
For the trial only, the direct HTTPS handler now uses a bound
HTTPSConnection send implementation. It retains stock TLS verification,
proxy-disabled/no-redirect behavior, and stdlib HTTP serialization. It
rechecks the exact window after actual TCP/TLS connect, sets the socket
timeout to the smaller remaining interval, and checks again before
each bytes send (including a separate POST body). Tunnel and file/
iterator send paths are not admitted. An expired connection is closed.
Actual urllib POST/GET regressions replace only connect and socket with
a synthetic delayed connection and assert zero bytes sent after either
UTC or monotonic expiry; no DNS/network/provider action occurs in tests.

### R4: exact one listing means no scheduled successor authority

The owner approved the first isolated 44-FZ Moscow segment only. R3's
separate SUCCESSOR-ADMISSION.json represents the broader finite 77/78
schedule; do not issue that receipt solely to support one listing.

R4 retains the unchanged broad scheduled gate and introduces the
separate ONE-LISTING-ADMISSION.json v2. It binds the same predecessor
HOLD, exact finite plan and manifest, exact R4 source package manifest,
PRIZ/77/2026-12-29/epNotificationEF2020 only, maximum one POST and two
GET, absolute UTC cutoff 2026-12-31T00:00:00Z, and explicitly
scheduler_activation=false. The ordinary stock scheduled CLI cannot
consume this receipt or its pin; even renaming it to the broader
receipt filename fails the broad schema and the narrow gate rejects
coexistence of a broad admission.

The trial now carries the narrow grant into the existing stock run.
Under both predecessor and successor pilot locks the stock run
validates its exact external approval and claim, rejects any prior
dispatch/terminal/journal, refuses plan roll or retries, and durably
consumes the one dispatch before the tick intent. At the existing
child admission boundary it verifies claim and dispatch again, exact
initial eight missing cells, exact selected cell/type, and fixed UTC
cutoff; R3's actual post-connect per-byte deadline remains unchanged.
Any uncertain completion consumes both claim and dispatch, not
permission to replay. The produced receipt explicitly distinguishes
one authorized source cell from the finite *planned* coverage.

The R4 source package itself is pinned: the exact manifest pins the
archived source, and the trial independently reconciles every regular
source member against the extracted tree (including no extra files
or symlinks). The same scope/source/approval is rechecked at dispatch.
No wider schedule authorization, no provider call in tests, and no
activation without fresh stock resource and existing native gates.

### R5: real supervisor argument order and retained failure evidence

The exact R4 one-use claim and dispatch were consumed; terminal HOLD
SHA d6fda25ee18170f568393d8f545b4a5d360e90ebb57c1bd1843f7b76ae3cb58b.
All eight planned cells remained MISSING; the exact queue cells,
blobs and scratch remained empty. Stock _capture durably creates
the cell intent before provider transport, and never removes it.
Do not interpret the missing source as an empty market result.

An isolated counterexample on exact sealed R4
a49abfc83e6e59efca930c1cca0608452094686482f306adb5fabefd1fa624e3
demonstrated the real progress supervisor appends the inherited pipe
descriptor last, but the optional-pin parser treated it as the optional
cutoff and tried to parse the cutoff string as an integer FD. The
worker was never reached; both cutoff and timeout-pin cases returned
UNCLASSIFIED, ordinary no-optional case remained correct. No provider
or live queue was accessed by the fixture.

R5 fixes the order (optional penultimate, progress FD last), rejects
malformed optional pins before worker, retains R3 actual connection/
HTTP-byte deadline and R4 narrow-only admission, and persists only
allowlisted supervisor status/reason plus durable cell-intent stage
in the terminal. It never emits exception text, URLs or credentials.
Real stock subprocess regressions use a denied socket/DNS fixture:
the corrected cutoff reaches intentionally denied *local settings*
and returns SETTINGS_REJECTED before a cell intent, with no POST/GET.

The consumed R4 home, claim, dispatch, terminal, HOLD, original queue
and source-package evidence are retained and must never be replayed.
If the owner separately authorizes one fresh attempt, R5 uses a new
disjoint queue/home, fresh key, exact prior-trial pins and independent
narrow approval. It validates old no-cell-intent/store state and
synthetic counterexample, locks the old home with the predecessor,
and refuses regular scheduled authorization entirely for this
recovery policy. Without that external owner/reviewer grant and current
stock gates there is no dispatch. No provider calls in this correction.
