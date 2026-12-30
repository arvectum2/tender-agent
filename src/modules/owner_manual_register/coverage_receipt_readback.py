"""Exact owner/card read-only coverage-stream receipt, unmounted service API.

Uses the same canonical coverage stream integrity checks and owner principal
as the existing read/write service. No new transport, authentication lane,
credential access, approval, or mutation. Never exposes raw actor IDs or
receipt bodies. The observation does not authorize a later write.
"""

from typing import Annotated, Literal

from pydantic import Field, TypeAdapter, field_validator, model_validator
from sqlalchemy import select

from . import analysis_service as analysis
from .analysis_catalog import Catalog
from .analysis_schemas import SHA, utc_text
from .chat_schemas import DealID, Request, TraceID
from .chat_service import _sha
from .coverage_models import OwnerCoverageReceipt
from .coverage_service import MAX_RECEIPTS, _stream
from .schemas import StrictModel
from .service import RegisterConflict, _authorized

Count = Annotated[int, Field(ge=0, le=MAX_RECEIPTS)]
Revision = Annotated[int, Field(ge=0)]
RegistryRevision = Annotated[int, Field(ge=1)]


class CoverageReceiptExpectation(StrictModel):
    registry_revision: RegistryRevision
    analysis_revision: Revision
    coverage_revision: Count
    receipt_count: Count
    ordered_receipt_chain_sha256: SHA

    @model_validator(mode="after")
    def shape(self):
        if self.coverage_revision > self.receipt_count:
            raise ValueError("coverage revision cannot exceed receipt count")
        return self


class CoverageReceiptReadRequest(Request):
    deal_id: DealID
    expectation: CoverageReceiptExpectation | None = None


class CoverageReceiptReadback(StrictModel):
    schema_name: Literal["ta.owner-coverage-readback/1"] = Field(alias="schema")
    correlation_id: TraceID
    organization_id: Literal["arvectum"]
    deal_id: DealID
    catalog_sha256: SHA
    registry_revision: RegistryRevision
    analysis_revision: Revision
    archived: bool
    coverage_revision: Count
    receipt_count: Count
    first_receipt_sha256: SHA | None
    tail_receipt_sha256: SHA | None
    ordered_receipt_chain_sha256: SHA
    actor_binding: Literal[
        "ALL_RECEIPTS_MATCH_CURRENT_OWNER", "ACTOR_MISMATCH", "NO_RECEIPTS"
    ]
    expectation_state: Literal[
        "NOT_REQUESTED", "EXACT_MATCH", "MISMATCH", "ACTOR_UNPROVEN"
    ]
    expected_revision_match: bool | None
    expected_count_match: bool | None
    expected_chain_match: bool | None
    observed_at_utc: str
    read_only: Literal[True] = True
    write_authorized: Literal[False] = False

    @field_validator("observed_at_utc")
    @classmethod
    def valid_clock(cls, value):
        return utc_text(value)

    @model_validator(mode="after")
    def consistent_result(self):
        nonempty = self.receipt_count > 0
        if (
            self.coverage_revision > self.receipt_count
            or nonempty != (self.first_receipt_sha256 is not None)
            or nonempty != (self.tail_receipt_sha256 is not None)
            or nonempty != (self.actor_binding != "NO_RECEIPTS")
            or (nonempty and self.first_receipt_sha256 == self.tail_receipt_sha256)
            != (self.receipt_count == 1)
        ):
            raise ValueError("inconsistent coverage readback count or actor binding")
        values = (
            self.expected_revision_match,
            self.expected_count_match,
            self.expected_chain_match,
        )
        if self.expectation_state == "NOT_REQUESTED":
            if any(v is not None for v in values):
                raise ValueError("unexpected expectation results")
        else:
            if any(type(v) is not bool for v in values):
                raise ValueError("complete expectation results required")
            expected_state = (
                "MISMATCH"
                if not all(values) or self.actor_binding == "ACTOR_MISMATCH"
                else "ACTOR_UNPROVEN"
                if self.actor_binding == "NO_RECEIPTS"
                else "EXACT_MATCH"
            )
            if self.expectation_state != expected_state:
                raise ValueError("coverage readback expectation inconsistent")
        return self


def ordered_coverage_receipt_digest(deal_id, receipt_sha256s):
    """Ordered exact hash only, no raw bodies or actor IDs."""
    TypeAdapter(DealID).validate_python(deal_id, strict=True)
    if (
        type(receipt_sha256s) not in (tuple, list)
        or len(receipt_sha256s) > MAX_RECEIPTS
    ):
        raise ValueError("bounded unique ordered receipt hashes required")
    adapter = TypeAdapter(SHA)
    for h in receipt_sha256s:
        adapter.validate_python(h, strict=True)
    if len(set(receipt_sha256s)) != len(receipt_sha256s):
        raise ValueError("duplicate ordered receipt hash")
    return _sha(
        {
            "schema": "ta.owner-coverage-ordered-receipts/1",
            "organization_id": "arvectum",
            "deal_id": deal_id,
            "receipt_sha256s": list(receipt_sha256s),
        }
    )


def _observation(session, owner, deal):
    rows, revision, tail, _ = _stream(session, owner.organization_id, deal)
    # Take immutable scalars before ORM objects can be refreshed later.
    hashes = tuple(row.receipt_sha256 for row in rows)
    if tail != (hashes[-1] if hashes else None):
        raise RegisterConflict("coverage readback tail mismatch")
    actor = (
        "NO_RECEIPTS"
        if not hashes
        else "ALL_RECEIPTS_MATCH_CURRENT_OWNER"
        if all(row.actor_id == owner.actor_id for row in rows)
        else "ACTOR_MISMATCH"
    )
    return revision, hashes, tail, actor


def get_coverage_receipt_readback(session, owner, request, *, catalog, now):
    """Exact canonical read owner scope only, inside caller's read transaction.

    Caller must use the already authenticated principal, never construct it
    from request fields. No lock or write; no pending unit-of-work accepted.
    Complete stream is validated twice, then exact latest head/tail rechecked.
    No assurance extends past this readback's observation.
    """
    _authorized(owner)
    if (
        owner.organization_id != "arvectum"
        or type(request) is not CoverageReceiptReadRequest
        or type(catalog) is not Catalog
    ):
        raise PermissionError("exact authenticated coverage read required")
    request = CoverageReceiptReadRequest.model_validate(request.model_dump(mode="json"))
    now = analysis._clock(now)
    if session.new or session.dirty or session.deleted:
        raise RegisterConflict("coverage readback requires clean read transaction")
    with session.no_autoflush:
        snapshot = analysis.get_analysis(
            session, owner, request.deal_id, catalog=catalog
        )
        anchor = analysis._anchor(session, owner.organization_id, request.deal_id)
        archived = anchor.archived_at is not None
        if anchor.revision != snapshot["registry_revision"]:
            raise RegisterConflict("coverage readback registry changed")
        observed = _observation(session, owner, request.deal_id)
        revision, hashes, tail, actor = observed
        if _observation(session, owner, request.deal_id) != observed:
            raise RegisterConflict("coverage readback stream changed")
        head = analysis._head(session, owner.organization_id, request.deal_id, catalog)
        anchor = analysis._anchor(session, owner.organization_id, request.deal_id)
        fresh_tail = session.scalar(
            select(OwnerCoverageReceipt.receipt_sha256)
            .where(
                OwnerCoverageReceipt.organization_id == owner.organization_id,
                OwnerCoverageReceipt.deal_id == request.deal_id,
            )
            .order_by(OwnerCoverageReceipt.sequence.desc())
            .limit(1)
        )
        if (
            anchor.revision != snapshot["registry_revision"]
            or (head.revision if head else 0) != snapshot["analysis_revision"]
            or (anchor.archived_at is not None) != archived
            or fresh_tail != tail
        ):
            raise RegisterConflict("coverage readback changed during observation")
    if session.new or session.dirty or session.deleted:
        raise RegisterConflict("coverage readback unexpectedly changed read session")
    digest = ordered_coverage_receipt_digest(request.deal_id, hashes)
    expected = request.expectation
    revisions_match = count_match = chain_match = None
    state = "NOT_REQUESTED"
    if expected is not None:
        revisions_match = (
            expected.registry_revision == snapshot["registry_revision"]
            and expected.analysis_revision == snapshot["analysis_revision"]
            and expected.coverage_revision == revision
        )
        count_match = expected.receipt_count == len(hashes)
        chain_match = expected.ordered_receipt_chain_sha256 == digest
        state = (
            "MISMATCH"
            if not (revisions_match and count_match and chain_match)
            or actor == "ACTOR_MISMATCH"
            else "ACTOR_UNPROVEN"
            if actor == "NO_RECEIPTS"
            else "EXACT_MATCH"
        )
    return CoverageReceiptReadback(
        schema="ta.owner-coverage-readback/1",
        correlation_id=request.correlation_id,
        organization_id=owner.organization_id,
        deal_id=request.deal_id,
        catalog_sha256=catalog.sha256,
        registry_revision=snapshot["registry_revision"],
        analysis_revision=snapshot["analysis_revision"],
        archived=archived,
        coverage_revision=revision,
        receipt_count=len(hashes),
        first_receipt_sha256=hashes[0] if hashes else None,
        tail_receipt_sha256=tail,
        ordered_receipt_chain_sha256=digest,
        actor_binding=actor,
        expectation_state=state,
        expected_revision_match=revisions_match,
        expected_count_match=count_match,
        expected_chain_match=chain_match,
        observed_at_utc=now.isoformat(),
    ).model_dump(mode="json", by_alias=True)
