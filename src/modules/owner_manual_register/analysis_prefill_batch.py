"""Opt-in transaction seam for already authorized prefill candidates.

No principal creation, DB discovery, commit, retry, provider or AI call.
The existing qualified service independently checks target/revision admission.
"""

from src.modules.owner_manual_register import analysis_prefill as p


def command_payloads(
    prepared,
    *,
    catalog_raw,
    organization_id,
    deal_id,
    batch_id,
    expected_revision,
    batch_scope_sha256=None,
):
    fields = p.catalog(catalog_raw)
    version, sha = p.catalog_identity(catalog_raw)
    p._require(
        type(prepared) is dict
        and prepared.get("catalog_sha256") == sha
        and prepared.get("catalog_version") == version
        and type(expected_revision) is int
        and expected_revision >= 0
    )
    revision = p._pin(prepared.get("source_revision"))
    p._id(batch_id)
    if batch_scope_sha256 is not None:
        p._pin(batch_scope_sha256)
    p._require(
        type(organization_id) is str
        and 0 < len(organization_id) <= 64
        and type(deal_id) is str
        and 0 < len(deal_id) <= 32
    )
    rows = prepared.get("extraction_candidates")
    p._require(type(rows) is list and len(rows) <= 5000)
    seen = set()
    out = []
    for row in rows:
        p._require(
            type(row) is dict and set(row) == {"field_id", "item_id", "assertions"}
        )
        field = row["field_id"]
        item = row["item_id"]
        spec = p._address(fields, field, item)
        p._require(not spec.get("canonical_projection") and (field, item) not in seen)
        seen.add((field, item))
        assertions = row["assertions"]
        p._require(
            type(assertions) is list
            and 0 < len(assertions) <= 64
            and all(
                type(a) is dict
                and a.get("source_revision") == revision
                and a.get("origin") in ("DECLARED", "INFERRED")
                for a in assertions
            )
        )
        # The same batch/target must produce the same key even if a caller
        # changes the body: existing service will reject idempotency conflict.
        key = "prefill:" + p._digest([organization_id, deal_id, batch_id, field, item])
        out.append(
            {
                "deal_id": deal_id,
                "expected_revision": expected_revision + len(out),
                "idempotency_key": key,
                "operation": "REPLACE_EXTRACTION",
                "field_id": field,
                "item_id": item,
                "assertions": assertions,
                "reason": "Existing evidence-bound analysis prefill",
            }
        )
    if batch_scope_sha256 is not None:
        for row in out:
            row["source_batch_id"] = batch_id
            row["source_batch_sha256"] = batch_scope_sha256
    return out


def apply_prefill_batch(
    session,
    principal,
    prepared,
    *,
    catalog_raw,
    catalog,
    deal_id,
    batch_id,
    expected_revision,
    clock,
    batch_scope_sha256=None,
):
    """One savepoint; outer transaction and authoritative readback belong to caller."""
    from .analysis_schemas import AnalysisCommand
    from .analysis_service import ExtractionPrincipal, apply_analysis_command

    version, sha = p.catalog_identity(catalog_raw)
    p._require(
        type(principal) is ExtractionPrincipal
        and session.in_transaction()
        and catalog.sha256 == sha
        and catalog.version == version
    )
    payloads = command_payloads(
        prepared,
        catalog_raw=catalog_raw,
        organization_id=principal.organization_id,
        deal_id=deal_id,
        batch_id=batch_id,
        expected_revision=expected_revision,
        batch_scope_sha256=batch_scope_sha256,
    )
    commands = [AnalysisCommand.model_validate(x) for x in payloads]
    if not commands:
        return {
            "state": "NO_CANDIDATES",
            "applied_count": 0,
            "analysis_revision": expected_revision,
        }
    events = []
    with session.begin_nested():
        for command in commands:
            result = apply_analysis_command(
                session, principal, command, catalog=catalog, clock=clock
            )
            p._require(
                result["deal_id"] == deal_id
                and result["catalog_sha256"] == sha
                and result["analysis_revision"] == command.expected_revision + 1
                and type(result.get("event_id")) is str
            )
            events.append(result["event_id"])
    # Savepoint success is not durable commit or current-state readback.
    return {
        "state": "STAGED_AWAIT_OUTER_COMMIT_AND_READBACK",
        "applied_count": len(events),
        "analysis_revision": expected_revision + len(events),
        "event_ids": events,
    }
