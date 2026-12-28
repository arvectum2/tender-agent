"""Server-only resolution of independently admitted positive review receipts.

No creation of grants, receipt registration, external calls or DB mutations.
Opaque digest selects only an explicitly bound private immutable record.
"""

from collections.abc import Callable
from dataclasses import dataclass
from datetime import datetime
from pathlib import Path
from typing import Literal

from pydantic import Field, model_validator

from .analysis_coverage import (
    Coverage,
    ReviewTarget,
    TrustedReview,
    exact_line_ref_verifier,
)
from .analysis_schemas import SHA, EvidenceRef, FactValue
from .chat_schemas import SourceLineRef
from .chat_service import _json_bytes, _sha
from .chat_source import _decode, _private_root, _read_pinned
from .schemas import StrictModel
from .service import OwnerPrincipal, _authorized

MAX_RECEIPT = 32768


class PositiveReviewRecord(StrictModel):
    schema_name: Literal["ta.owner-positive-review/1"] = Field(alias="schema")
    target: ReviewTarget
    law: Literal["44"]
    procedure_id: str = Field(pattern=r"^[0-9]{19}$")
    source_revision: SHA
    source_admission_sha256: SHA
    field_review_plan_sha256: SHA
    mapping_review_sha256: SHA
    independent_acceptance_sha256: SHA
    owner_authorization_sha256: SHA
    state: Literal["REVIEWED_FOUND", "QUALIFIED_CONDITION_FOUND"]
    fact: FactValue
    reviewed_at_utc: str
    source_refs: list[SourceLineRef] = Field(min_length=1, max_length=16)
    condition_summary: str | None = Field(default=None, max_length=512)

    @model_validator(mode="after")
    def check_shape(self):
        if datetime.fromisoformat(self.reviewed_at_utc).utcoffset() is None:
            raise ValueError("review clock must be aware")
        if self.target.fact_sha256 != _sha(self.fact.model_dump(mode="json")):
            raise ValueError("reviewed fact differs from target digest")
        if self.state == "REVIEWED_FOUND":
            if (
                self.fact.state not in {"KNOWN", "NOT_APPLICABLE"}
                or self.condition_summary is not None
            ):
                raise ValueError("mapped positive fact or explicit N/A required")
        elif self.fact.state != "UNKNOWN" or self.condition_summary is None:
            raise ValueError("positive condition leaves scalar unknown")
        keys = {(x.document_id, x.locator, x.text_sha256) for x in self.source_refs}
        if len(keys) != len(self.source_refs):
            raise ValueError("duplicate mapping source references")
        return self


def _need(ok):
    if not ok:
        raise PermissionError("positive review custody not admitted")


def _digest(value):
    return (
        type(value) is str
        and len(value) == 64
        and all(c in "0123456789abcdef" for c in value)
    )


@dataclass(frozen=True, slots=True)
class PositiveReviewResolver:
    """Private deployment composition. File contents alone confer no authority.

    verify_admission must independently validate actual owner authorization,
    mapping review, independent acceptance and current source/target scope.
    source_index independently resolves exact owner/deal/revision qualified lines.
    Neither callback is transport-supplied. No generic filesystem/path request.
    """

    owner: OwnerPrincipal
    root: Path
    admitted_receipts: tuple[str, ...]
    verify_admission: Callable
    source_index: Callable
    source_current: Callable
    clock: Callable

    def __post_init__(self):
        _authorized(self.owner)
        _need(
            self.owner.organization_id == "arvectum"
            and type(self.admitted_receipts) is tuple
            and 0 < len(self.admitted_receipts) <= 4096
            and len(set(self.admitted_receipts)) == len(self.admitted_receipts)
            and all(_digest(x) for x in self.admitted_receipts)
            and all(
                callable(f)
                for f in (
                    self.verify_admission,
                    self.source_index,
                    self.source_current,
                    self.clock,
                )
            )
        )

    def _read(self, digest):
        _need(digest in self.admitted_receipts)
        raw = _read_pinned(
            _private_root(self.root), digest + ".json", digest, MAX_RECEIPT
        )
        # Reject alternate encodings/duplicate keys, not just matched semantics.
        item = PositiveReviewRecord.model_validate(_decode(raw))
        _need(raw == _json_bytes(item.model_dump(mode="json", by_alias=True)) + b"\n")
        return item

    def resolve_review(self, owner, target, digest, now):
        _authorized(owner)
        _need(
            owner == self.owner
            and type(target) is ReviewTarget
            and (target.organization_id, target.actor_id)
            == (owner.organization_id, owner.actor_id)
            and type(now) is datetime
            and now.utcoffset() is not None
        )
        item = self._read(digest)
        _need(item.target == target)
        reviewed = datetime.fromisoformat(item.reviewed_at_utc)
        fresh = self.clock()
        _need(
            type(fresh) is datetime
            and fresh.utcoffset() is not None
            and reviewed <= now <= fresh
            and self.verify_admission(owner, item, digest, fresh) is True
            and self.source_current(owner, target, item.source_revision, fresh) is True
        )
        index = self.source_index(owner, target, item.source_revision, fresh)
        refs = []
        for r in item.source_refs:
            key = (r.document_id, r.locator, r.text_sha256)
            admitted = index.get(key) if type(index) is dict else None
            _need(
                type(admitted) is dict
                and admitted.get("source_revision") == item.source_revision
            )
            refs.append(
                EvidenceRef.model_validate(
                    {**admitted, "ref_id": "line:" + _sha([item.source_revision, *key])}
                )
            )
        _need(exact_line_ref_verifier(index, item.source_revision)(tuple(refs)))
        coverage = Coverage(
            state=item.state,
            source_revision=item.source_revision,
            reviewed_at_utc=item.reviewed_at_utc,
            evidence_refs=refs,
            scope="QUALIFIED_DOCUMENT_PACKET",
            condition_summary=item.condition_summary,
        )
        after = self.clock()
        _need(
            type(after) is datetime
            and after.utcoffset() is not None
            and fresh <= after
            and self._read(digest) == item
            and self.verify_admission(owner, item, digest, after) is True
            and self.source_current(owner, target, item.source_revision, after) is True
        )
        return TrustedReview(
            target=target,
            coverage=coverage,
            reviewed_at=reviewed,
            receipt_sha256=digest,
            field_search_plan_sha256=item.field_review_plan_sha256,
            field_search_completed=True,
            provenance="DIRECT_DOCUMENT_STATEMENT"
            if item.state == "REVIEWED_FOUND"
            else "SOURCE_LINKED_UNCLASSIFIED",
            mapping_or_rule_sha256=item.mapping_review_sha256,
        )

    def verify_receipt(self, review):
        _need(type(review) is TrustedReview)
        return (
            self.resolve_review(
                self.owner, review.target, review.receipt_sha256, self.clock()
            )
            == review
        )

    def qualify_refs(self, target, revision, refs):
        _need(
            type(target) is ReviewTarget
            and (target.organization_id, target.actor_id)
            == (self.owner.organization_id, self.owner.actor_id)
        )
        # This callback can also establish traceability for an old source-linked
        # assertion, while positive coverage still requires admitted receipt.
        now = self.clock()
        return exact_line_ref_verifier(
            self.source_index(self.owner, target, revision, now), revision
        )(refs)
