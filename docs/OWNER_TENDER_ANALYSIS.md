# Owner procurement analysis storage (source candidate)

Migration 130 adds three tables, foreign-keyed through the existing
organization/deal owner anchor. No change to old deals, owner lifecycle,
handoffs, discovery source, or monitoring. Empty analysis has revision zero.
Canonical projections (including registered title, identity, amounts and
owner outcome) are read dynamically; neither source extraction nor analysis
override can rewrite them.

The exact Spec015 catalog v1.1.0 is hash pinned. Each field has an effective
typed value/state, zero or more extracted assertions and a distinct owner
override. Unknown and not applicable carry no value; known false is not
unknown; conflict is produced by the reducer. Manual overrides may be
cleared explicitly; the immutable analysis event retains before and result.
New manual occurrences use stable server-generated manual UUID keys and
source occurrences cannot impersonate these keys. Other fields of an
existing occurrence share its key. There is no automatic lifecycle action.

One caller-owned transaction and owner-anchor row lock protect CAS. A
replayed exact request returns its original result; the same key with
another request is a conflict. Organization and actor are trusted server
principal fields, never supplied by the browser. Writes on archived
tenders are disabled; archived history remains readable to its owner.
Source preparation uses a separate unmounted extraction principal.
Verified declarations require exact independently admitted source revision
and assertion digest; a different verified source revision cannot supersede
old evidence without explicitly admitted ordering. Newer unverified
evidence is retained and flagged for review, not presented as an unqualified
current value. Derivation parent references require evidence admission.

The query matches typed effective values, never absent values for false
or zero. Numeric intervals use exact money currency/quantity units/time
basis. Predicates in one repeated section must match the same item. Only
explicit opt-in includes inference; unverified changed source is review.
Current bounded owner query uses one database read snapshot for all matching
record and relevant occurrence fields, deterministic deal-ID cursor and exact
remaining match count (bounded to 1,000 records); it rejects larger scopes
rather than claiming partial coverage. Scalar typed ordering keeps unknown and
incomparable values last, stable deal-ID ties, explicit currency/time basis.
Repeated item ordering is not inferred. This is not a market-wide filter.

The source service is not mounted in production. Qualification must include
isolated PostgreSQL 19 migration/role tests, exact owner portal binding,
restricted grants to new current tables and INSERT-only audit, backup,
and existing read-only production data/worker compatibility. No production
migration or permission changes are implied by source tests. Production
rollback disables the new owner analysis feature and preserves data/audit;
the source migration downgrade is for disposable qualification only.
