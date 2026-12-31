# WSF-07B exact one-record finite pilot

Separate opt-in policy and receipt. The application does not enable this
profile from its environment. A separately reviewed composition must supply
the exact private selection explicitly. Missing (default) or mixed selection
does not extend the existing finite or standing path.

- The producer policy schema is `arvectum.tender.internal-procurement-access/3`;
  the receipt schema is `arvectum.tender.internal-procurement-activation/3`.
  The closed profile is `finite_exact_one_record`. The new owner decision is
  independent of and cannot be inferred from any historical permission.
- The reviewed historical manifest is a scope ceiling only. Exactly one ID
  already in that scope is allowed, with the same binding and database. A
  dedicated scoped bearer is separately pinned, not a reactivation of the
  retired bearer. The actual bearer and IDs are not published.
- The receipt pins the exact decision, producer release and contract, both
  policy digests, and the historical manifest. It carries exact integer
  `admitted_count=1`, profile, and the precise UTC start and exclusive end,
  no more than one hour apart. No count of excluded records is asserted.
  The current project authority must independently allow that time window.
- The existing `x-arvectum-wsf07b-successor` single-value /2 framing and
  payload /1 are unchanged. Require agreement before read and after read.
  Wrong, missing, partial, expired or revoked scope is refused. There is no
  fallback to standing or to the old finite policy.

The producer tests exercise the actual guarded ASGI entry, real projection,
response serialization and invented query results: no database or network.
The AMC finite counterpart, trusted same-connection proof, current ownership
approval, provisioned scoped credential, and product deployment remain
separate requirements. This code is not an authorization to activate them.
