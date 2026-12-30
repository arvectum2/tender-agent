"""Review receipt requalification planner, no receipt registration or DB write.

Offline comparison is explicitly non-authorizing. The server-only planner
additionally requires the canonical authenticated principal and independently
trusted historical-admission/current-source callbacks. Even that result is
only a proposed new target for a separately approved review receipt.
"""

import hashlib
from dataclasses import asdict, dataclass
from datetime import datetime

from .analysis_coverage import exact_line_ref_verifier
from .analysis_quality import _bound_rows
from .analysis_schemas import EvidenceRef, FactValue
from .analysis_service import _effective, _field_view
from .chat_service import _json_bytes, _sha
from .chat_source import _decode
from .coverage_service import _compatible
from .positive_review_custody import MAX_RECEIPT, PositiveReviewRecord


def _need(ok):
    if not ok:
        raise PermissionError("exact coverage requalification scope required")


def _digest(value):
    return (
        type(value) is str
        and len(value) == 64
        and all(c in "0123456789abcdef" for c in value)
    )


def _record(raw, digest):
    _need(
        type(raw) is bytes
        and 0 < len(raw) <= MAX_RECEIPT
        and _digest(digest)
        and hashlib.sha256(raw).hexdigest() == digest
    )
    item = PositiveReviewRecord.model_validate(_decode(raw))
    _need(raw == _json_bytes(item.model_dump(mode="json", by_alias=True)) + b"\n")
    return item


SOURCE_SENSITIVE_REGISTRY_KEYS = (
    "title",
    "customer_name",
    "nmc_kopecks",
    "currency",
    "source_url",
    "reported_eis_url",
    "reported_etp_url",
    "reported_source",
    "service_kind",
)


def _procedure_identity(tender, item):
    identity = tender["identity"]
    _need(
        tender.get("archived") is False
        and tender.get("source") == "OWNER_REPORTED"
        and tender.get("reported_procedure_id") == item.procedure_id
        and tender.get("law") == item.law
        and "reported_lot" in tender
        and tender["reported_lot"] is None
        and type(identity) is dict
        and type(identity.get("manual_id")) is str
        and bool(identity["manual_id"])
        and identity.get("lot_confirmed") is False
        and all(
            k in identity and identity[k] is None
            for k in ("native_id", "namespace", "authority_id", "lot_id")
        )
    )
    _need(all(k in tender for k in SOURCE_SENSITIVE_REGISTRY_KEYS))
    return (
        identity["manual_id"],
        tuple(tender[k] for k in SOURCE_SENSITIVE_REGISTRY_KEYS),
    )


def _field(tender, snapshot, catalog, item, now):
    target = item.target
    rows = _bound_rows(tender, snapshot, catalog, target.deal_id, now)
    address = (target.field_id, target.item_id)
    _need(address in rows)
    field = next(
        f for f in snapshot["fields"] if (f["field_id"], f["item_id"]) == address
    )
    spec = catalog.lookup(*address)
    _need(
        spec.canonical_projection is None
        and spec.read_only_origin != "SOURCE_OBSERVATION"
        and "owner_override" in field
    )
    if field["updated_revision"] == 0:
        _need(all(field.get(k) == v for k, v in _field_view(spec).items()))
    else:
        _need(
            field["effective"]
            == _effective(spec, field["extracted"], field["owner_override"])
        )
    fact = FactValue(
        state=field["effective"]["state"], value=field["effective"]["value"]
    )
    return field, target.model_copy(
        update={
            "registry_revision": snapshot["registry_revision"],
            "analysis_revision": snapshot["analysis_revision"],
            "field_updated_revision": field["updated_revision"],
            "fact_sha256": _sha(fact.model_dump(mode="json")),
        }
    )


def _qualified_refs(item, index):
    if type(index) is not dict:
        return False
    refs = []
    for ref in item.source_refs:
        key = (ref.document_id, ref.locator, ref.text_sha256)
        qualified = index.get(key)
        if (
            type(qualified) is not dict
            or qualified.get("source_revision") != item.source_revision
        ):
            return False
        evidence = EvidenceRef.model_validate(
            {**qualified, "ref_id": "line:" + _sha([item.source_revision, *key])}
        )
        if datetime.fromisoformat(evidence.observed_at_utc) > datetime.fromisoformat(
            item.reviewed_at_utc
        ):
            return False
        refs.append(evidence)
    return exact_line_ref_verifier(index, item.source_revision)(tuple(refs)) is True


def compare_historical_positive(
    *,
    receipt_raw,
    receipt_sha256,
    historical_coverage_receipt_sha256,
    old_tender,
    old_snapshot,
    current_tender,
    current_snapshot,
    catalog,
    source_index,
    now,
):
    """No owner auth asserted; exact historical and current row comparison only."""
    item = _record(receipt_raw, receipt_sha256)
    _need(
        _digest(historical_coverage_receipt_sha256)
        and type(now) is datetime
        and now.utcoffset() is not None
        and datetime.fromisoformat(item.reviewed_at_utc) <= now
        and _procedure_identity(old_tender, item)
        == _procedure_identity(current_tender, item)
    )
    old, old_target = _field(old_tender, old_snapshot, catalog, item, now)
    current, fresh = _field(current_tender, current_snapshot, catalog, item, now)
    _need(
        old_target == item.target
        and fresh.registry_revision >= old_target.registry_revision
        and fresh.analysis_revision >= old_target.analysis_revision
        and fresh.catalog_sha256 == catalog.sha256
    )
    old_revision = old["effective"].get("source_revision")
    current_revision = current["effective"].get("source_revision")
    _need(old_revision in (None, item.source_revision))
    refs_qualified = _qualified_refs(item, source_index)
    # Full field equality includes field revision, effective facts, references,
    # origins, assertion IDs, owner override, and exact extracted assertions.
    unchanged = old == current
    already_compatible = unchanged and _compatible(old_target, fresh)
    state = (
        "HISTORICAL_FIELD_CHANGED_REQUIRES_NEW_SEMANTIC_REVIEW"
        if not unchanged
        else "SOURCE_REFERENCES_NOT_REQUALIFIED"
        if not refs_qualified
        else "EXISTING_FIELD_REVIEW_COMPATIBLE_BY_STOCK_POLICY"
        if already_compatible
        else "UNCHANGED_REQUIRES_AUTHORIZED_REQUALIFICATION"
    )
    return {
        "schema": "ta.positive-review-requalification-comparison/1",
        "state": state,
        "field_id": item.target.field_id,
        "item_id": item.target.item_id,
        "historical_review_sha256": receipt_sha256,
        "historical_coverage_receipt_sha256": historical_coverage_receipt_sha256,
        "historical_target": item.target.model_dump(mode="json"),
        "old_field_sha256": _sha(old),
        "current_field_sha256": _sha(current),
        "old_source_revision": old_revision,
        "current_source_revision": current_revision,
        "receipt_source_revision": item.source_revision,
        "old_fact": item.fact.model_dump(mode="json"),
        "current_fact": {
            "state": current["effective"]["state"],
            "value": current["effective"]["value"],
        },
        "old_coverage_state": item.state,
        "exact_field_unchanged": unchanged,
        "source_refs_requalified": refs_qualified,
        "proposed_target": fresh.model_dump(mode="json")
        if unchanged and refs_qualified and not already_compatible
        else None,
        "historical_authorization_verified": False,
        "new_review_authorized": False,
        "legal_current_status_verified": False,
        "mutation_performed": False,
    }


def verify_committed_historical_review(
    session,
    owner,
    item,
    receipt_sha256,
    coverage_receipt_sha256,
    *,
    verify_historical_admission,
    now,
):
    """Server-side read only: validate existing canonical stream + old authority.

    Independent historical-admission verifier is deployment composition. It
    must establish that *the old receipt then* was actually authorized, not
    assert that its old registry revision is still current.
    """
    from .coverage_service import CoverageCommand, _stream
    from .service import _authorized

    _authorized(owner)
    _need(
        type(item) is PositiveReviewRecord
        and (owner.organization_id, owner.actor_id)
        == (item.target.organization_id, item.target.actor_id)
        and _digest(receipt_sha256)
        and _digest(coverage_receipt_sha256)
        and hashlib.sha256(
            _json_bytes(item.model_dump(mode="json", by_alias=True)) + b"\n"
        ).hexdigest()
        == receipt_sha256
        and callable(verify_historical_admission)
        and type(now) is datetime
        and now.utcoffset() is not None
        and datetime.fromisoformat(item.reviewed_at_utc) <= now
        and verify_historical_admission(owner, item, receipt_sha256, now) is True
    )
    rows, _, _, _ = _stream(session, owner.organization_id, item.target.deal_id)
    matches = [row for row in rows if row.receipt_sha256 == coverage_receipt_sha256]
    _need(len(matches) == 1)
    committed = matches[0]
    command = CoverageCommand.model_validate(committed.request)
    coverage = committed.projection["coverage"]
    expected_ref_ids = {
        "line:" + _sha([item.source_revision, r.document_id, r.locator, r.text_sha256])
        for r in item.source_refs
    }
    _need(
        committed.change_kind == "REVIEW"
        and committed.actor_id == owner.actor_id
        and command.target == item.target
        and command.review_receipt_sha256 == receipt_sha256
        and coverage["state"] == item.state
        and coverage["source_revision"] == item.source_revision
        and coverage["reviewed_at_utc"] == item.reviewed_at_utc
        and coverage["condition_summary"] == item.condition_summary
        and len(coverage["evidence_refs"]) == len(expected_ref_ids)
        and {r["ref_id"] for r in coverage["evidence_refs"]} == expected_ref_ids
        and committed.projection["provenance"]["state"]
        == (
            "DIRECT_DOCUMENT_STATEMENT"
            if item.state == "REVIEWED_FOUND"
            else "SOURCE_LINKED_UNCLASSIFIED"
        )
        and verify_historical_admission(owner, item, receipt_sha256, now) is True
    )
    # No new receipt, no update, return only historical proof.
    return True


@dataclass(frozen=True, slots=True)
class ReadbackPreimagePins:
    """Exact typed readback projection commitments for a trusted verifier.

    Ordered addresses bind each supplied projection; the verifier must match
    its independently held historical authenticated readback and perform a
    fresh canonical current read, not merely check these digests' syntax.
    """

    old_tender_sha256: str
    current_tender_sha256: str
    old_snapshot_sha256: str
    current_snapshot_sha256: str
    old_field_sha256: str
    current_field_sha256: str
    old_addresses: tuple[tuple[str, str | None], ...]
    current_addresses: tuple[tuple[str, str | None], ...]


def _readback_pins(
    old_tender, old_snapshot, current_tender, current_snapshot, old_field, current_field
):
    return ReadbackPreimagePins(
        _sha(old_tender),
        _sha(current_tender),
        _sha(old_snapshot),
        _sha(current_snapshot),
        _sha(old_field),
        _sha(current_field),
        tuple((row["field_id"], row["item_id"]) for row in old_snapshot["fields"]),
        tuple((row["field_id"], row["item_id"]) for row in current_snapshot["fields"]),
    )


def plan_authorized_requalification(
    *,
    owner,
    receipt_raw,
    receipt_sha256,
    historical_coverage_receipt_sha256,
    old_tender,
    old_snapshot,
    current_tender,
    current_snapshot,
    catalog,
    now,
    historical_commit_verified,
    verify_readback_preimages,
    source_current,
    source_index,
):
    """Trusted server planner. No transport-supplied callbacks or principal.

    historical_commit_verified is composed over the canonical coverage
    service (see verify_committed_historical_review) and independently pinned
    historical owner/semantic authority. verify_readback_preimages MUST
    independently verify the exact old retained/current canonical typed
    readback bytes, target rows and ordered projection addresses for the
    authenticated principal, not trust caller-supplied snapshots. The
    source_current/index callbacks bind the actual fresh target and source.
    No callback grants permission to register a new receipt.
    """
    from .service import _authorized

    _authorized(owner)
    item = _record(receipt_raw, receipt_sha256)
    _need(
        (owner.organization_id, owner.actor_id)
        == (item.target.organization_id, item.target.actor_id)
        and type(now) is datetime
        and now.utcoffset() is not None
        and all(
            callable(c)
            for c in (
                historical_commit_verified,
                verify_readback_preimages,
                source_current,
                source_index,
            )
        )
        and historical_commit_verified(
            owner, item, receipt_sha256, historical_coverage_receipt_sha256, now
        )
        is True
    )
    old_field, old_target = _field(old_tender, old_snapshot, catalog, item, now)
    current_field, fresh = _field(current_tender, current_snapshot, catalog, item, now)
    _need(old_target == item.target)
    target_pins = (
        _sha(old_target.model_dump(mode="json")),
        _sha(fresh.model_dump(mode="json")),
    )
    pins = _readback_pins(
        old_tender,
        old_snapshot,
        current_tender,
        current_snapshot,
        old_field,
        current_field,
    )
    _need(
        verify_readback_preimages(owner, old_target, fresh, pins, now) is True
        and source_current(owner, fresh, item.source_revision, now) is True
    )
    index = source_index(owner, fresh, item.source_revision, now)
    result = compare_historical_positive(
        receipt_raw=receipt_raw,
        receipt_sha256=receipt_sha256,
        historical_coverage_receipt_sha256=historical_coverage_receipt_sha256,
        old_tender=old_tender,
        old_snapshot=old_snapshot,
        current_tender=current_tender,
        current_snapshot=current_snapshot,
        catalog=catalog,
        source_index=index,
        now=now,
    )
    _need(
        source_current(owner, fresh, item.source_revision, now) is True
        and historical_commit_verified(
            owner, item, receipt_sha256, historical_coverage_receipt_sha256, now
        )
        is True
        and verify_readback_preimages(owner, old_target, fresh, pins, now) is True
        and pins
        == _readback_pins(
            old_tender,
            old_snapshot,
            current_tender,
            current_snapshot,
            old_field,
            current_field,
        )
        and result["old_field_sha256"] == pins.old_field_sha256
        and result["current_field_sha256"] == pins.current_field_sha256
        and target_pins
        == (
            _sha(old_target.model_dump(mode="json")),
            _sha(fresh.model_dump(mode="json")),
        )
        and item == _record(receipt_raw, receipt_sha256)
    )
    result["readback_preimages_verified"] = True
    result["readback_preimage_commitment_sha256"] = _sha(asdict(pins))
    result["historical_authorization_verified"] = True
    result["scope"] = "CANONICAL_OWNER_HISTORICAL_COMMIT_AND_CURRENT_SOURCE_PLAN_ONLY"
    if result["proposed_target"] is not None:
        # Commitment binds the old admitted semantic review, exact field
        # preimages, same source, new revisions and original canonical actor.
        result["requalification_plan_sha256"] = _sha(
            {
                "schema": "ta.positive-review-requalification-plan/1",
                "historical_review_sha256": receipt_sha256,
                "historical_coverage_receipt_sha256": historical_coverage_receipt_sha256,
                "old_target": result["historical_target"],
                "fresh_target": result["proposed_target"],
                "old_field_sha256": result["old_field_sha256"],
                "current_field_sha256": result["current_field_sha256"],
                "source_revision": item.source_revision,
            }
        )
    # Even a positive unchanged result cannot mint a new authorization or
    # reuse the old approval marker for a new ReviewTarget.
    return result


def check_requalified_receipt(
    *, new_receipt_raw, new_receipt_sha256, verify_new_admission, plan_inputs
):
    """Validate a separately created, admitted review against a fresh plan.

    Trusted server composition only. No receipt bytes are created or
    registered here. After this check, normal CoverageCommand and
    apply_coverage_review still need their own current authorization,
    resolver/admission, stream CAS and transaction. A stale receipt remains
    historical; this is not a way to relabel it or re-use its grant.
    """
    _need(type(plan_inputs) is dict and callable(verify_new_admission))
    plan = plan_authorized_requalification(**plan_inputs)
    _need(plan["state"] == "UNCHANGED_REQUIRES_AUTHORIZED_REQUALIFICATION")
    old = _record(plan_inputs["receipt_raw"], plan_inputs["receipt_sha256"])
    new = _record(new_receipt_raw, new_receipt_sha256)
    _need(
        new.target.model_dump(mode="json") == plan["proposed_target"]
        and new.field_review_plan_sha256 == plan["requalification_plan_sha256"]
        and new.owner_authorization_sha256 != old.owner_authorization_sha256
        and new.independent_acceptance_sha256 != old.independent_acceptance_sha256
        and new.mapping_review_sha256 == old.mapping_review_sha256
        and new.law == old.law
        and new.procedure_id == old.procedure_id
        and new.source_revision == old.source_revision
        and new.fact == old.fact
        and new.state == old.state
        and new.source_refs == old.source_refs
        and new.condition_summary == old.condition_summary
        and new.reviewed_at_utc == old.reviewed_at_utc
        and verify_new_admission(
            plan_inputs["owner"],
            new,
            new_receipt_sha256,
            plan["requalification_plan_sha256"],
            plan_inputs["now"],
        )
        is True
    )
    # Rebuild the plan to enforce the old-history and current-source checks
    # after the independent new-admission verification, too.
    _need(
        plan_authorized_requalification(**plan_inputs) == plan
        and verify_new_admission(
            plan_inputs["owner"],
            new,
            new_receipt_sha256,
            plan["requalification_plan_sha256"],
            plan_inputs["now"],
        )
        is True
    )
    return {
        "state": "ADMITTED_NEW_RECEIPT_MATCHES_EXACT_REQUALIFICATION_PLAN",
        "review_receipt_sha256": new_receipt_sha256,
        "target": new.target.model_dump(mode="json"),
        "requalification_plan_sha256": plan["requalification_plan_sha256"],
        "new_receipt_admission_verified": True,
        "write_authorized": False,
        "mutation_performed": False,
    }
