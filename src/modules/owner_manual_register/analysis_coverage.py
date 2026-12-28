"""Non-mounted field coverage/provenance projection from trusted review receipts.

Semantic fact state, coverage, source traceability, legal currentness and owner
review are independent axes. No DB mutation, source search or promotion.
"""

from dataclasses import dataclass
from datetime import datetime
from typing import Literal

from pydantic import Field, model_validator

from .analysis_catalog import Catalog
from .analysis_schemas import FIELD_ID, ITEM_ID, SHA, EvidenceRef, FactValue, safe_text
from .chat_service import _sha
from .schemas import StrictModel
from .service import OwnerPrincipal, _authorized

CoverageState = Literal[
    "UNRECORDED",
    "NOT_REVIEWED",
    "REVIEW_PENDING",
    "SOURCE_UNAVAILABLE",
    "REVIEWED_NOT_FOUND",
    "REVIEWED_FOUND",
    "QUALIFIED_CONDITION_FOUND",
]
CoverageScope = Literal["NONE", "QUALIFIED_DOCUMENT_PACKET", "EXTERNAL_SOURCE_REQUIRED"]
ProvenanceState = Literal[
    "UNRECORDED",
    "SOURCE_UNCLEAR",
    "SOURCE_LINKED_UNCLASSIFIED",
    "DIRECT_DOCUMENT_STATEMENT",
    "ANALYTIC_DERIVATION",
    "OWNER_ATTESTED",
]


class Coverage(StrictModel):
    state: CoverageState = "UNRECORDED"
    source_revision: SHA | None = None
    reviewed_at_utc: str | None = None
    evidence_refs: list[EvidenceRef] = Field(default_factory=list, max_length=16)
    scope: CoverageScope = "NONE"
    condition_summary: str | None = Field(default=None, max_length=512)

    @model_validator(mode="after")
    def shape(self):
        if self.state == "QUALIFIED_CONDITION_FOUND":
            if self.condition_summary is None:
                raise ValueError("qualified condition needs reviewed summary")
            safe_text(self.condition_summary, 1024)
            if any(x in self.condition_summary for x in ("\n", "\t", "<", ">", "://")):
                raise ValueError("condition summary must be bounded plain text")
        elif self.condition_summary is not None:
            raise ValueError("condition summary requires qualified condition")
        if self.state in {"UNRECORDED", "NOT_REVIEWED"} and (
            self.source_revision is not None
            or self.reviewed_at_utc is not None
            or self.evidence_refs
            or self.scope != "NONE"
        ):
            raise ValueError("unreviewed coverage is not a search receipt")
        if self.state in {
            "REVIEWED_FOUND",
            "REVIEWED_NOT_FOUND",
            "QUALIFIED_CONDITION_FOUND",
        } and (
            not self.source_revision
            or not self.reviewed_at_utc
            or not self.evidence_refs
            or self.scope != "QUALIFIED_DOCUMENT_PACKET"
        ):
            raise ValueError("document review requires exact qualified scope")
        if self.reviewed_at_utc:
            when = datetime.fromisoformat(self.reviewed_at_utc)
            if when.utcoffset() is None:
                raise ValueError("review clock must be timezone-aware")
        ids = {r.ref_id for r in self.evidence_refs}
        if len(ids) != len(self.evidence_refs) or any(
            r.kind not in {"SOURCE_DOCUMENT", "SOURCE_RECORD"}
            or r.source_revision != self.source_revision
            for r in self.evidence_refs
        ):
            raise ValueError("coverage evidence must be unique exact source refs")
        return self


class Provenance(StrictModel):
    state: ProvenanceState = "UNRECORDED"
    source_traceability: Literal["UNRECORDED", "BOUND", "UNRESOLVED"] = "UNRECORDED"
    legal_current_status: Literal["UNVERIFIED"] = "UNVERIFIED"
    owner_review: Literal["UNRECORDED", "ATTESTED"] = "UNRECORDED"


class ReviewTarget(StrictModel):
    organization_id: str
    actor_id: str
    deal_id: str
    catalog_sha256: SHA
    field_id: FIELD_ID
    item_id: ITEM_ID | None
    registry_revision: int = Field(ge=1)
    analysis_revision: int = Field(ge=0)
    field_updated_revision: int = Field(ge=0)
    fact_sha256: SHA

    @model_validator(mode="after")
    def scope(self):
        if (
            self.organization_id != "arvectum"
            or not self.actor_id
            or not self.deal_id
            or self.field_updated_revision > self.analysis_revision
        ):
            raise ValueError("exact scoped review target required")
        return self


@dataclass(frozen=True, slots=True)
class TrustedReview:
    """Server-only proof; flags must be verified from independent receipts."""

    target: ReviewTarget
    coverage: Coverage
    reviewed_at: datetime
    receipt_sha256: str
    field_search_plan_sha256: str | None = None
    packet_inventory_complete: bool = False
    all_originals_complete: bool = False
    required_packet_complete: bool = False
    extraction_complete_for_search: bool = False
    field_search_completed: bool = False
    provenance: ProvenanceState = "UNRECORDED"
    mapping_or_rule_sha256: str | None = None
    qualified_parent_assertion_ids: tuple[str, ...] = ()


def _need(ok):
    if not ok:
        raise PermissionError("qualified field review not admitted")


def _digest(value):
    return (
        type(value) is str
        and len(value) == 64
        and all(c in "0123456789abcdef" for c in value)
    )


def project_review(
    *,
    owner: OwnerPrincipal,
    target: ReviewTarget,
    fact: FactValue,
    catalog: Catalog,
    trusted_review: TrustedReview | None,
    now: datetime,
    verify_receipt,
    qualify_refs,
):
    """Validate receipt for exact current fact preimage, no persistence.

    Both callbacks must be trusted independent server composition, not caller
    flags. Missing metadata does not prove a field was never searched.
    """
    _authorized(owner)
    _need(
        type(target) is ReviewTarget
        and type(fact) is FactValue
        and type(catalog) is Catalog
        and target.catalog_sha256 == catalog.sha256
        and (owner.organization_id, owner.actor_id)
        == (target.organization_id, target.actor_id)
        and target.fact_sha256 == _sha(fact.model_dump(mode="json"))
        and type(now) is datetime
        and now.utcoffset() is not None
    )
    spec = catalog.fields.get(target.field_id)
    _need(spec is not None and (spec.group is None) == (target.item_id is None))
    spec.validate(fact)
    if trusted_review is None:
        return Coverage(), Provenance()
    r = trusted_review
    _need(
        type(r) is TrustedReview
        and r.target == target
        and type(r.coverage) is Coverage
        and _digest(r.receipt_sha256)
        and type(r.reviewed_at) is datetime
        and r.reviewed_at.utcoffset() is not None
        and r.reviewed_at <= now
        and callable(verify_receipt)
        and verify_receipt(r) is True
    )
    coverage = Coverage.model_validate(r.coverage.model_dump(mode="json"))
    if coverage.reviewed_at_utc is not None:
        _need(datetime.fromisoformat(coverage.reviewed_at_utc) == r.reviewed_at)
    if coverage.evidence_refs:
        _need(
            callable(qualify_refs)
            and qualify_refs(
                target, coverage.source_revision, tuple(coverage.evidence_refs)
            )
            is True
        )
        _need(
            all(
                datetime.fromisoformat(e.observed_at_utc) <= r.reviewed_at
                for e in coverage.evidence_refs
            )
        )
    if coverage.state in {
        "REVIEWED_FOUND",
        "REVIEWED_NOT_FOUND",
        "QUALIFIED_CONDITION_FOUND",
    }:
        _need(
            spec.canonical_projection is None
            and spec.read_only_origin != "SOURCE_OBSERVATION"
        )
    if coverage.state == "REVIEWED_NOT_FOUND":
        _need(
            fact.state == "UNKNOWN"
            and _digest(r.field_search_plan_sha256)
            and all(
                v is True
                for v in (
                    r.packet_inventory_complete,
                    r.all_originals_complete,
                    r.required_packet_complete,
                    r.extraction_complete_for_search,
                    r.field_search_completed,
                )
            )
        )
    if coverage.state == "REVIEWED_FOUND":
        _need(
            fact.state in {"KNOWN", "NOT_APPLICABLE"}
            and (
                fact.state != "NOT_APPLICABLE"
                or r.provenance == "DIRECT_DOCUMENT_STATEMENT"
            )
            and r.field_search_completed is True
            and _digest(r.field_search_plan_sha256)
        )
    if coverage.state == "QUALIFIED_CONDITION_FOUND":
        _need(
            fact.state == "UNKNOWN"
            and r.field_search_completed is True
            and _digest(r.field_search_plan_sha256)
            and _digest(r.mapping_or_rule_sha256)
            and r.provenance == "SOURCE_LINKED_UNCLASSIFIED"
        )
    kind = r.provenance
    trace = "BOUND" if coverage.evidence_refs else "UNRECORDED"
    review = "UNRECORDED"
    if kind == "DIRECT_DOCUMENT_STATEMENT":
        _need(
            coverage.state == "REVIEWED_FOUND"
            and fact.state in {"KNOWN", "NOT_APPLICABLE"}
            and coverage.evidence_refs
            and _digest(r.mapping_or_rule_sha256)
        )
    elif kind == "ANALYTIC_DERIVATION":
        _need(
            fact.state == "KNOWN"
            and _digest(r.mapping_or_rule_sha256)
            and type(r.qualified_parent_assertion_ids) is tuple
            and 0 < len(r.qualified_parent_assertion_ids) <= 16
            and len(set(r.qualified_parent_assertion_ids))
            == len(r.qualified_parent_assertion_ids)
            and all(
                type(p) is str and 0 < len(p) <= 128
                for p in r.qualified_parent_assertion_ids
            )
        )
    elif kind == "OWNER_ATTESTED":
        # Verifier must independently validate actual owner review, not actor alone.
        review = "ATTESTED"
    elif kind == "SOURCE_LINKED_UNCLASSIFIED":
        _need(coverage.evidence_refs)
    elif kind == "SOURCE_UNCLEAR":
        _need(not coverage.evidence_refs)
        trace = "UNRESOLVED"
    else:
        _need(kind == "UNRECORDED")
    return coverage, Provenance(
        state=kind, source_traceability=trace, owner_review=review
    )


def exact_line_ref_verifier(index, source_revision):
    """Compile already admitted source lines to an exact reference verifier.

    The input comes from the independent source resolver; this establishes
    traceability only, never meaning, legal status or a search conclusion.
    """
    if type(index) is not dict or not index or not _digest(source_revision):
        raise PermissionError("qualified source line index required")
    matched = {}
    for key, admitted in index.items():
        if type(key) is not tuple or len(key) != 3 or type(admitted) is not dict:
            raise PermissionError("qualified source line index malformed")
        if admitted.get("source_revision") != source_revision:
            raise PermissionError("qualified source revision mismatch")
        ref_id = "line:" + _sha([source_revision, *key])
        if ref_id in matched:
            raise PermissionError("duplicate qualified reference")
        # Some original lines cannot become valid evidence locators. They
        # cannot qualify a reference, but unrelated exact references remain.
        try:
            matched[ref_id] = EvidenceRef.model_validate({**admitted, "ref_id": ref_id})
        except ValueError:
            continue

    def verify(refs):
        return bool(refs) and all(
            type(r) is EvidenceRef
            and r.source_revision == source_revision
            and matched.get(r.ref_id) == r
            for r in refs
        )

    return verify
