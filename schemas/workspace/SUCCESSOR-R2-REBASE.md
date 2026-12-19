# WSF-07B producer successor R2: offline rebase checkpoint

This is the historical producer R2 delta replayed onto the independently
reviewed wire contract. The payload remains
`arvectum.tender.internal-procurement-reference/1`. This review does not
select a deployed release, publish a successor policy, change admission or
enable any live process.

The optional successor path must reject any disagreement among the selected
producer contract/release, producer policy, legacy binding, consumer policy
and independently chosen receipt. The declared set is exactly the previously
admitted identities, not merely the same count. Missing or duplicate
handshakes, substitute identities, and changed or revoked records deny before
release of a response; no fallback from successor to legacy. A shape-compatible
response does not prove authority or actual loaded producer identity.

The local checkpoints use generated policy documents and an ASGI in-memory
reader. They do not start a service, open a real database, read a real manifest
or contact a consumer. The old finite window is untouched. The full launcher,
live grants, exact process/route selection, joint D1/D2 and operational use
remain intentionally unclaimed. Release manifests, authenticated decisions and
actual rollback must be selected and accepted separately.
