"""Independent immutable review receipt service, not a public tool route."""

from uuid import uuid4

from pydantic import Field
from sqlalchemy import select

from . import analysis_service as analysis
from .analysis_catalog import Catalog
from .analysis_coverage import (
    Coverage,
    Provenance,
    ReviewTarget,
    TrustedReview,
    project_review,
)
from .analysis_schemas import SHA, EvidenceRef, FactValue
from .chat_service import _sha
from .coverage_models import OwnerCoverageReceipt
from .schemas import StrictModel
from .service import RegisterConflict, _authorized

MAX_RECEIPTS = 4096


class CoverageCommand(StrictModel):
    target: ReviewTarget
    expected_coverage_revision: int = Field(ge=0)
    idempotency_key: str = Field(min_length=1, max_length=128)
    review_receipt_sha256: SHA


def _need(ok):
    if not ok:
        raise RegisterConflict("coverage stream preimage or receipt mismatch")


def _request_hash(data):
    return _sha({"schema": "ta.owner-coverage-command/1", "request": data})


def _receipt_payload(row):
    return {
        "schema": "ta.owner-coverage-receipt/1",
        "receipt_id": row.receipt_id,
        "organization_id": row.organization_id,
        "deal_id": row.deal_id,
        "actor_id": row.actor_id,
        "sequence": row.sequence,
        "before_revision": row.before_revision,
        "after_revision": row.after_revision,
        "change_kind": row.change_kind,
        "idempotency_key": row.idempotency_key,
        "request_sha256": row.request_sha256,
        "previous_sha256": row.previous_sha256,
        "request": row.request,
        "projection": row.projection,
        "observed_at_utc": row.observed_at_utc,
    }


def _address(target):
    return target.field_id, target.item_id


def _stream(session, org, deal):
    rows = session.scalars(
        select(OwnerCoverageReceipt)
        .where(
            OwnerCoverageReceipt.organization_id == org,
            OwnerCoverageReceipt.deal_id == deal,
        )
        .order_by(OwnerCoverageReceipt.sequence)
        .limit(MAX_RECEIPTS + 1)
        .execution_options(populate_existing=True)
    ).all()
    return _validate_stream(rows, org, deal)


def _validate_stream(rows, org, deal):
    _need(len(rows) <= MAX_RECEIPTS)
    revision, previous, latest = 0, None, {}
    for seq, row in enumerate(rows, 1):
        _need(type(row.request) is dict and type(row.projection) is dict)
        command = CoverageCommand.model_validate(row.request)
        target = command.target
        address = _address(target)
        _need(
            (target.organization_id, target.deal_id, target.actor_id)
            == (org, deal, row.actor_id)
            and command.idempotency_key == row.idempotency_key
            and command.expected_coverage_revision == row.before_revision == revision
            and row.sequence == seq
            and row.previous_sha256 == previous
            and row.request_sha256 == _request_hash(row.request)
            and row.receipt_sha256 == _sha(_receipt_payload(row))
            and set(row.projection) == {"coverage", "provenance"}
        )
        Coverage.model_validate(row.projection["coverage"])
        Provenance.model_validate(row.projection["provenance"])
        if row.change_kind == "REVIEW":
            _need(row.after_revision == revision + 1)
            latest[address] = row
        else:
            prior = latest.get(address)
            _need(
                row.change_kind == "NO_CHANGE"
                and row.after_revision == revision
                and prior is not None
                and prior.request["target"] == row.request["target"]
                and prior.request["review_receipt_sha256"]
                == row.request["review_receipt_sha256"]
                and prior.projection == row.projection
            )
        revision, previous = row.after_revision, row.receipt_sha256
    return rows, revision, previous, latest


def _field_target(owner, snapshot, field):
    fact = FactValue(
        state=field["effective"]["state"], value=field["effective"]["value"]
    )
    return ReviewTarget(
        organization_id=owner.organization_id,
        actor_id=owner.actor_id,
        deal_id=snapshot["deal_id"],
        catalog_sha256=snapshot["catalog_sha256"],
        field_id=field["field_id"],
        item_id=field["item_id"],
        registry_revision=snapshot["registry_revision"],
        analysis_revision=snapshot["analysis_revision"],
        field_updated_revision=field["updated_revision"],
        fact_sha256=_sha(fact.model_dump(mode="json")),
    ), fact


def _projection(
    *,
    owner,
    catalog,
    target,
    fact,
    receipt_sha,
    now,
    resolve_review,
    verify_receipt,
    qualify_refs,
    source_current,
):
    # Resolve independently admitted immutable proof, never trust request flags.
    r = resolve_review(owner, target, receipt_sha, now)
    _need(type(r) is TrustedReview and r.receipt_sha256 == receipt_sha)
    coverage, provenance = project_review(
        owner=owner,
        target=target,
        fact=fact,
        catalog=catalog,
        trusted_review=r,
        now=now,
        verify_receipt=verify_receipt,
        qualify_refs=qualify_refs,
    )
    _need(coverage.state != "UNRECORDED")
    if coverage.source_revision is not None:
        _need(source_current(owner, target, coverage.source_revision, now) is True)
    return {
        "coverage": coverage.model_dump(mode="json"),
        "provenance": provenance.model_dump(mode="json"),
    }


def _result(row, *, replayed, current_revision):
    return {
        "receipt": {**_receipt_payload(row), "receipt_sha256": row.receipt_sha256},
        "replayed": replayed,
        "current_coverage_revision": current_revision,
    }


def apply_coverage_review(
    session,
    owner,
    command,
    *,
    catalog,
    now,
    authorize_review,
    resolve_review,
    verify_receipt,
    qualify_refs,
    source_current,
):
    """Stage one authorized review receipt; caller owns transaction and commit."""
    _authorized(owner)
    if type(command) is not CoverageCommand or type(catalog) is not Catalog:
        raise PermissionError("typed coverage command required")
    command = CoverageCommand.model_validate(command.model_dump(mode="json"))
    target = command.target
    if (
        (target.organization_id, target.actor_id, target.catalog_sha256)
        != (owner.organization_id, owner.actor_id, catalog.sha256)
        or not all(
            callable(f)
            for f in (
                authorize_review,
                resolve_review,
                verify_receipt,
                qualify_refs,
                source_current,
            )
        )
        or authorize_review(owner, command) is not True
    ):
        raise PermissionError("separate scoped coverage authorization required")
    now = analysis._clock(now)
    # Existing owner anchor serializes lifecycle, analysis and coverage writers.
    analysis._anchor(session, owner.organization_id, target.deal_id, lock=True)
    rows, revision, previous, latest = _stream(
        session, owner.organization_id, target.deal_id
    )
    data = command.model_dump(mode="json")
    fingerprint = _request_hash(data)
    prior = session.scalar(
        select(OwnerCoverageReceipt).where(
            OwnerCoverageReceipt.organization_id == owner.organization_id,
            OwnerCoverageReceipt.idempotency_key == command.idempotency_key,
        )
    )
    if prior is not None:
        _need(
            prior.actor_id == owner.actor_id
            and prior.deal_id == target.deal_id
            and prior.request_sha256 == fingerprint
            and prior.request == data
            and any(r.receipt_id == prior.receipt_id for r in rows)
        )
        return _result(prior, replayed=True, current_revision=revision)
    _need(revision == command.expected_coverage_revision and len(rows) < MAX_RECEIPTS)
    analysis._anchor(session, owner.organization_id, target.deal_id, mutable=True)
    snapshot = analysis.get_analysis(session, owner, target.deal_id, catalog=catalog)
    matches = [
        f
        for f in snapshot["fields"]
        if (f["field_id"], f["item_id"]) == _address(target)
    ]
    _need(len(matches) == 1)
    fresh, fact = _field_target(owner, snapshot, matches[0])
    _need(fresh == target)
    projection = _projection(
        owner=owner,
        catalog=catalog,
        target=target,
        fact=fact,
        receipt_sha=command.review_receipt_sha256,
        now=now,
        resolve_review=resolve_review,
        verify_receipt=verify_receipt,
        qualify_refs=qualify_refs,
        source_current=source_current,
    )
    old = latest.get(_address(target))
    noop = (
        old is not None
        and old.request["target"] == data["target"]
        and old.request["review_receipt_sha256"] == command.review_receipt_sha256
        and old.projection == projection
    )
    # No-op still records immutable request receipt, but not coverage revision.
    _need(authorize_review(owner, command) is True)
    src = projection["coverage"]["source_revision"]
    if src is not None:
        _need(source_current(owner, target, src, now) is True)
    row = OwnerCoverageReceipt(
        receipt_id=str(uuid4()),
        organization_id=owner.organization_id,
        deal_id=target.deal_id,
        actor_id=owner.actor_id,
        sequence=len(rows) + 1,
        before_revision=revision,
        after_revision=revision + (not noop),
        change_kind="NO_CHANGE" if noop else "REVIEW",
        idempotency_key=command.idempotency_key,
        request_sha256=fingerprint,
        previous_sha256=previous,
        request=data,
        projection=projection,
        observed_at_utc=now.isoformat(),
    )
    row.receipt_sha256 = _sha(_receipt_payload(row))
    session.add(row)
    session.flush()
    return _result(row, replayed=False, current_revision=row.after_revision)


def _compatible(old, fresh):
    """Unrelated analysis events need not erase a field-specific proof.

    Never relabel historical receipt revision as current review. Registry,
    catalog, actor, exact address/field preimage must remain equal.
    """
    a = old.model_dump(mode="json")
    b = fresh.model_dump(mode="json")
    previous = a.pop("analysis_revision")
    current = b.pop("analysis_revision")
    return previous <= current and a == b


def _read_current_review(
    row,
    *,
    owner,
    fresh,
    fact,
    catalog,
    now,
    resolve_review,
    verify_receipt,
    qualify_refs,
    source_current,
):
    if row is None:
        return None
    command = CoverageCommand.model_validate(row.request)
    if not _compatible(command.target, fresh):
        return None
    try:
        candidate = _projection(
            owner=owner,
            catalog=catalog,
            target=command.target,
            fact=fact,
            receipt_sha=command.review_receipt_sha256,
            now=now,
            resolve_review=resolve_review,
            verify_receipt=verify_receipt,
            qualify_refs=qualify_refs,
            source_current=source_current,
        )
    except (PermissionError, LookupError, RegisterConflict):
        return None
    _need(candidate == row.projection)
    src = candidate["coverage"]["source_revision"]
    return candidate, (command.target, src) if src is not None else None


def get_analysis_with_coverage(
    session,
    owner,
    deal_id,
    *,
    catalog,
    now,
    resolve_review,
    verify_receipt,
    qualify_refs,
    source_current,
):
    """Read overlay. No locking/writing; stale or unavailable proof is not renewed."""
    _authorized(owner)
    if type(catalog) is not Catalog or not all(
        callable(f)
        for f in (resolve_review, verify_receipt, qualify_refs, source_current)
    ):
        raise PermissionError("trusted coverage reader required")
    now = analysis._clock(now)
    snapshot = analysis.get_analysis(session, owner, deal_id, catalog=catalog)
    rows, revision, previous, latest = _stream(session, owner.organization_id, deal_id)
    fields = []
    current_proofs = []
    for field in snapshot["fields"]:
        fresh, fact = _field_target(owner, snapshot, field)
        row = latest.get(_address(fresh))
        projection = {
            "coverage": Coverage().model_dump(mode="json"),
            "provenance": Provenance().model_dump(mode="json"),
        }
        reviewed = _read_current_review(
            row,
            owner=owner,
            fresh=fresh,
            fact=fact,
            catalog=catalog,
            now=now,
            resolve_review=resolve_review,
            verify_receipt=verify_receipt,
            qualify_refs=qualify_refs,
            source_current=source_current,
        )
        if reviewed is not None:
            candidate, binding = reviewed
            projection = candidate
            if binding is not None:
                current_proofs.append(binding)
        if projection["provenance"]["state"] == "UNRECORDED":
            # Existing evidence is not a coverage receipt. Independently recheck
            # current field's exact original-line references; no interpretation
            # promotion, no search conclusion, no current legal claim.
            source_revision = field["effective"].get("source_revision")
            raw_refs = field["effective"].get("evidence_refs") or []
            if source_revision is not None and raw_refs:
                refs = tuple(EvidenceRef.model_validate(r) for r in raw_refs)
                try:
                    bound = qualify_refs(fresh, source_revision, refs) is True
                except (PermissionError, LookupError, RegisterConflict):
                    bound = False
                provenance = Provenance(
                    state="SOURCE_LINKED_UNCLASSIFIED" if bound else "SOURCE_UNCLEAR",
                    source_traceability="BOUND" if bound else "UNRESOLVED",
                )
                projection = {
                    **projection,
                    "provenance": provenance.model_dump(mode="json"),
                }
        fields.append({**field, **projection})
    _need(
        all(
            source_current(owner, target, src, now) is True
            for target, src in current_proofs
        )
    )
    head = analysis._head(session, owner.organization_id, deal_id, catalog)
    anchor = analysis._anchor(session, owner.organization_id, deal_id)
    fresh_tail = session.scalar(
        select(OwnerCoverageReceipt.receipt_sha256)
        .where(
            OwnerCoverageReceipt.organization_id == owner.organization_id,
            OwnerCoverageReceipt.deal_id == deal_id,
        )
        .order_by(OwnerCoverageReceipt.sequence.desc())
        .limit(1)
    )
    _need(
        anchor.revision == snapshot["registry_revision"]
        and (head.revision if head is not None else 0) == snapshot["analysis_revision"]
        and fresh_tail == previous
    )
    return {
        **snapshot,
        "fields": fields,
        "coverage_revision": revision,
        "coverage_receipts": len(rows),
    }
