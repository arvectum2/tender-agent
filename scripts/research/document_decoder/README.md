# Local isolated document evidence (v2)

This is the opt-in GPB offline consumer for the pinned LAB decoder. It does not
activate acquisition, change a live service, publish an image, or authorize
production. The default GPB and SIBUR v1 modes and existing stored evidence
remain unchanged.

The explicit mode is gpb-isolated-offline in
scripts.research.run_technical_evidence. It reads the existing GPB detail
references and capture receipts under the existing GPB root, validates source
bytes, and writes only the private isolated-v2 directory. Artifacts are
immutable by source SHA; the report is derived by fresh isolated replay.
A successful report is lexical evidence only, never a verified procurement
scope or award. If state.json is not finished, a previously written report
must not be treated as the current run's completed report. No native
fallback. The mode is intentionally not enabled by an existing scheduler.

Local required image:
- tag: arvectum/document-decoder:lab-20261206-r7-compat
- ID: sha256:ebbc620e9627da9334613923bc8b172fce0d89491cbcca4914a5bea63bd04ea6
- parent R7: sha256:c5a8c58a85b7773cd21fe4289813e08c11928e6dc1e9e98eae141c8d92b9771f
- compatibility worker SHA256: d679406e1fb1b0e0ed2db3a1f589982bcec4bed9eba471e13c3b10b8b2052a58

Image acquisition, build and source evidence are retained in the approved
local ArvectumSafe LAB. This repository consumer is not a redistribution
package or full reproducible image build. The independent R6-R1/R7 report
and the separate ZIP compatibility qualification are retained with the
repository reconciliation checkpoint. Do not retire the pinned image or
its source evidence as part of Git branch cleanup.

One active decoder launch per service UID uses the account's registered
home directory, .arvectum-document-decoder-v2. The admission lock and
durable pending token are shared across checkouts. Uncertain cleanup or
interruption blocks later admission. Explicit recovery of that exact token
is provided by admission.reconcile(token); it keeps the marker unless the
owned run is confirmed terminal. Do not delete the marker based on a
missing container alone. The operator must resolve a missing/corrupt
journal separately. No automatic recovery sweep or permission to remove
unrelated containers.

The container envelope is the accepted nonroot, read-only, network-none,
no-host-mount LAB envelope (256MiB, .5 CPU, 32 PIDs, 32MiB /tmp, 8MiB shm,
35-second launch budget plus bounded control/cleanup, 16MiB response).
This is not a host-global memory/CPU guarantee or a claim about unrelated
Docker workloads. Receipts are consistency evidence, not attestation.

Offline tests are default-safe. The actual local image test in
tests/test_isolated_document_decoder.py is opt-in through
ARVECTUM_DECODER_LOCAL_TEST=1; its journal and inputs are synthetic scratch.
