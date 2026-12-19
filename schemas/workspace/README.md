# WSF-07B procurement reference

Tender Agent already emits `arvectum.tender.internal-procurement-reference/1`.
The [JSON Schema](procurement-reference-v1.schema.json) describes that **existing
read-only response**, not a new endpoint. The product source is
[`read_internal_procurement`](../../src/modules/procurement_portfolio/workspace_reference.py).
The [example](fixtures/procurement-reference-v1.synthetic.json) is wholly fictional.
It is for offline consumer development and must never be substituted for an unavailable source.

## What the AMC view can say

- The rows describe **only the exact admitted set**. They are not a portfolio list
  or a count of all tenders. No response, an access denial and a valid observation
  are different states. A missing source is not an empty portfolio.
- `workflow_status` is an internal stage. A recorded decision and a screening
  recommendation are separate fields. Only a recorded decision may carry `DEFER`
  or `GO_WITH_CONDITIONS`; neither field is verified owner approval.
- Submission and outcome are internal evidence records, not external confirmation.
  Even an outcome code of `WON` does not establish a legal result.
  Null evidence means **not observed**, never “not submitted” or “lost”.
- The source envelope contains binding pins used by the existing trusted consumer.
  The browser uses the **Workspace** projection
  (`arvectum.workspace.internal-procurement-reference/1`), not this source
  envelope, and must not receive the database or binding pins.

## Boundaries

All object shapes are closed. The ID and pin syntax describes **the endpoint's
admitted wire response**, not every scope a caller could construct in memory.
Dates describe UTC; the producer emits ISO strings with a UTC offset. The schema
checks their shape; JSON Schema engines may treat `format: date-time` as an
annotation. The trusted consumer must parse and reject impossible calendar dates
as well as stale or future evidence. Structural validation alone **cannot**
check admission, release or binding against trusted policy, exact/unique identities, fresh
observations, chronology, maximum encoded response size, or authorization before
and after the read. Those checks stay at the existing product and Workspace
boundaries. No policy, grant, cache, automatic refresh, or production transport
is introduced here.

Run the offline conformance suite in the project's development environment:

```sh
python -m unittest discover -s tests -p test_workspace_reference_wire.py
```

The suite exercises the real projection against scripted in-memory query results;
it does not start a service or open a database. Exact dependency-lock/platform
qualification is a separate gate.
