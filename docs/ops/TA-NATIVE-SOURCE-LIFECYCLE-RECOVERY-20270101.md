# Native source lifecycle recovery: bounded source candidate

Recovered one portable, effect-free lifecycle predicate from the historical
accepted native coordinator (exact digest in module docstring). The original
coordinator and actual native launcher remain byte-identical and are not
published. The private config and actual machine paths remain outside Git.
No new executor, dispatch, authority, or receipt issuer is introduced.

The current native launcher loads a hash-pinned earlier launcher and policy
bundle for registration, database role checks, socket identity, and readiness
publication. The historical coordinator loads a pinned earlier coordinator
and database migration helper. These transitive native implementations are
not tracked in this repository. Their current exact private provenance must
be admitted before restoring their portable operational portions. The old
coordinator cannot be reused for a source-only activation: it explicitly
invokes DB133 additive migration, while the old native launcher binds the
historical DB activation to its candidate source release and package.

The existing `source_release_binding_v8.py` verifier consumes actual /4 TA,
/4 ARC and V8 AMC successor receipts plus role and existing authorization
evidence. It is a post-event verifier, never pre-cutover authority. Preserve
historical DB activation byte-identically; use the existing source-only
binding, independently admitted operation and exact old-release rollback
preimages. No operational producer, migration, feature flag, permission,
credential or deployment is added by the restored predicate. Recovery of the
portable old lifecycle's external dependencies remains a prerequisite to
actual switch; do not substitute new process-control or approval mechanisms.
