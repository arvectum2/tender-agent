"""Bounded typed owner-chat service; authentication is never a request field."""

from typing import Annotated, Literal

from pydantic import Field, StringConstraints, model_validator

from .analysis_schemas import FIELD_ID, AnalysisCommand, FactValue, FilterQuery
from .schemas import (
    Command,
    Facts,
    Key,
    Money,
    Place,
    Revision,
    SourceIdentity,
    StrictModel,
    Text,
)

TraceID = Annotated[str, StringConstraints(pattern=r"^[A-Za-z0-9:_-]{1,128}$")]
DealID = Annotated[str, StringConstraints(pattern=r"^[A-Za-z0-9_-]{1,32}$")]
Digest = Annotated[str, StringConstraints(pattern=r"^[0-9a-f]{64}$")]


class Request(StrictModel):
    correlation_id: TraceID


class ListRequest(Request):
    include_archived: bool = False
    limit: Annotated[int, Field(ge=1, le=100)] = 50
    after_deal_id: DealID | None = None
    sort_by: Literal[
        "deal_id",
        "title",
        "customer_name",
        "nmc_kopecks",
        "offer_kopecks",
        "award_kopecks",
        "owner_place",
        "competitor_winner_kopecks",
        "law",
        "owner_decision",
        "owner_outcome",
    ] = "deal_id"
    sort_descending: bool = False


class SearchRequest(ListRequest):
    query: Text | None = None
    procedure_id: Key | None = None
    law: Literal["44", "223", "OTHER", "UNKNOWN"] | None = None
    owner_decision: Literal["UNDECIDED", "GO", "NO_GO", "DEFER"] | None = None
    owner_outcome: (
        Literal[
            "PENDING",
            "WON",
            "LOST",
            "SECOND_PLACE",
            "REJECTED",
            "CANCELLED",
            "WITHDRAWN",
        ]
        | None
    ) = None
    submitted: bool | None = None
    owner_place: Place | None = None
    competitor_winner_kopecks: Money | None = None
    source_url: Text | None = None
    authority_id: Key | None = None
    namespace: Key | None = None
    native_id: Key | None = None
    lot_id: Key | None = None
    lot_confirmed: bool | None = None
    reported_source: Key | None = None
    reported_lot: Key | None = None
    analysis_filter: FilterQuery | None = None

    @model_validator(mode="after")
    def exact_search_lane(self):
        if self.analysis_filter is not None and (
            self.query is not None
            or self.procedure_id is not None
            or self.law is not None
            or self.owner_decision is not None
            or self.owner_outcome is not None
            or any(
                getattr(self, key) is not None
                for key in (
                    "submitted",
                    "owner_place",
                    "competitor_winner_kopecks",
                    "source_url",
                    "authority_id",
                    "namespace",
                    "native_id",
                    "lot_id",
                    "lot_confirmed",
                    "reported_source",
                    "reported_lot",
                )
            )
            or self.sort_by != "deal_id"
            or self.sort_descending
            or self.include_archived
            or self.after_deal_id is not None
            or "limit" in self.model_fields_set
            or self.analysis_filter.limit > 100
        ):
            raise ValueError("analysis filter has its own scope and cursor")
        return self


class GetRequest(Request):
    deal_id: DealID


class ChatFacts(Facts):
    legacy_origin: None = None
    identity: SourceIdentity = Field(
        default_factory=lambda: SourceIdentity(manual_id="chat-unresolved")
    )


class CreateRequest(Request):
    expected_revision: Revision = 0
    idempotency_key: Key
    title: Text
    customer_name: Text | None = None
    facts: ChatFacts

    @model_validator(mode="after")
    def no_legacy_import(self):
        if self.expected_revision != 0:
            raise ValueError("create starts revision zero")
        if self.facts.legacy_origin is not None:
            raise ValueError("legacy import is a separately qualified operation")
        return self


class ChatUpdateCommand(Command):
    operation: Literal[
        "EDIT",
        "RECORD_SUBMITTED",
        "RETRACT_SUBMISSION",
        "RECORD_DECISION",
        "RECORD_OUTCOME",
        "RECORD_RANKING",
    ]
    create: None = None


class UpdateRequest(Request):
    command: ChatUpdateCommand

    @model_validator(mode="after")
    def no_attach_or_prepare(self):
        if self.command.operation not in {
            "EDIT",
            "RECORD_SUBMITTED",
            "RETRACT_SUBMISSION",
            "RECORD_DECISION",
            "RECORD_OUTCOME",
            "RECORD_RANKING",
        }:
            raise ValueError("unsupported generic update")
        return self


class ArchiveRequest(GetRequest):
    expected_revision: Annotated[int, Field(ge=1)]
    idempotency_key: Key
    correction_reason: Text


class AnalysisGetRequest(GetRequest):
    include_catalog: bool = True


class ChatAnalysisCommand(AnalysisCommand):
    operation: Literal["SET_OVERRIDE", "CLEAR_OVERRIDE"]
    assertions: None = None
    expected_registry_revision: None = None
    source_batch_id: None = None
    source_batch_sha256: None = None
    evidence_refs: Annotated[list, Field(max_length=0)] = Field(default_factory=list)


class AnalysisUpdateRequest(Request):
    expected_registry_revision: Annotated[int, Field(ge=1)]
    command: ChatAnalysisCommand

    @model_validator(mode="after")
    def owner_override_only(self):
        if self.command.operation not in {"SET_OVERRIDE", "CLEAR_OVERRIDE"}:
            raise ValueError("extraction requires qualified preparation")
        if self.command.evidence_refs:
            raise ValueError("owner chat cannot admit source evidence")
        return self


Alias = Annotated[str, StringConstraints(pattern=r"^[A-Za-z0-9_-]{1,32}$")]


class SourceLineRef(StrictModel):
    document_id: Key
    locator: Annotated[str, StringConstraints(min_length=1, max_length=512)]
    text_sha256: Digest


class InterpretationCandidate(StrictModel):
    field_id: FIELD_ID
    fact: FactValue
    evidence: Annotated[list[SourceLineRef], Field(max_length=16)] = Field(
        default_factory=list
    )
    evidence_ids: Annotated[list[Alias], Field(max_length=16)] = Field(
        default_factory=list
    )
    note: Annotated[str, StringConstraints(min_length=1, max_length=1024)]
    occurrence_ref: SourceLineRef | None = None
    occurrence_evidence_id: Alias | None = None
    occurrence_index: Annotated[int, Field(ge=0, le=100)] = 0

    @model_validator(mode="after")
    def evidence_shape(self):
        if self.fact.state not in {"KNOWN", "NOT_APPLICABLE"}:
            raise ValueError("unsupported or unknown interpretation stays unfilled")
        if bool(self.evidence) == bool(self.evidence_ids):
            raise ValueError("choose direct or compact exact evidence references")
        if self.occurrence_ref is not None and self.occurrence_evidence_id is not None:
            raise ValueError("choose one occurrence anchor")
        if (
            self.occurrence_ref is None
            and self.occurrence_evidence_id is None
            and self.occurrence_index != 0
        ):
            raise ValueError("occurrence index needs exact anchored source line")
        if (
            self.occurrence_evidence_id is not None
            and self.occurrence_evidence_id not in self.evidence_ids
        ):
            raise ValueError("occurrence anchor must be among compact source refs")
        if len(set(self.evidence_ids)) != len(self.evidence_ids):
            raise ValueError("duplicate compact evidence")
        if self.occurrence_ref is not None and self.occurrence_ref not in self.evidence:
            raise ValueError("occurrence anchor must be among the admitted source refs")
        if len(
            {(e.document_id, e.locator, e.text_sha256) for e in self.evidence}
        ) != len(self.evidence):
            raise ValueError("duplicate interpretation evidence")
        return self


class StructuredInterpretation(StrictModel):
    law: Literal["44", "223"]
    procedure_id: Key
    source_revision: Digest
    evidence_table: Annotated[dict[Alias, SourceLineRef], Field(max_length=512)] = (
        Field(default_factory=dict)
    )
    candidates: Annotated[
        list[InterpretationCandidate], Field(min_length=1, max_length=500)
    ]

    @model_validator(mode="after")
    def all_refs_present(self):
        used = {key for row in self.candidates for key in row.evidence_ids}
        if used != set(self.evidence_table):
            raise ValueError(
                "compact evidence table must contain exactly referenced aliases"
            )
        return self


class PrefillRequest(GetRequest):
    expected_revision: Revision
    expected_registry_revision: Annotated[int, Field(ge=1)]
    idempotency_key: Key
    prepared_evidence_ref: Digest | None = None
    interpretation: StructuredInterpretation | None = None

    @model_validator(mode="after")
    def exact_prefill_mode(self):
        if (self.prepared_evidence_ref is None) == (self.interpretation is None):
            raise ValueError(
                "choose one qualified immutable bundle or structured source interpretation"
            )
        return self


class MarketCandidatesRequest(Request):
    query: Text | None = None
    law: Literal["44", "223"] | None = None
    profile: Literal["arvectum-it", "arvectum-it-223"] | None = None
    max_nmc_kopecks: Annotated[int, Field(ge=1, le=10**15)] | None = None
    include_review: bool = False
    limit: Annotated[int, Field(ge=1, le=100)] = 30


class SourceDocumentsRequest(Request):
    law: Literal["44", "223"]
    procedure_id: Key
    source_revision: Digest
    document_id: Key | None = None
    offset: Annotated[int, Field(ge=0, le=1000000)] = 0
    limit: Annotated[int, Field(ge=1, le=50)] = 20

    @model_validator(mode="after")
    def page_needs_document(self):
        if self.document_id is None and self.offset != 0:
            raise ValueError("extract cursor requires exact document")
        return self


class HistoryRequest(GetRequest):
    limit: Annotated[int, Field(ge=1, le=100)] = 50


# Bounded internal receipt-read extension; separately admitted deployment only.
COVERAGE_RECEIPT_READ_OPERATION = "tender_coverage_receipt_readback"
MAX_COVERAGE_READBACK_RECEIPTS = 4096
CoverageReceiptCount = Annotated[int, Field(ge=0, le=MAX_COVERAGE_READBACK_RECEIPTS)]


class CoverageReceiptExpectation(StrictModel):
    registry_revision: Annotated[int, Field(ge=1)]
    analysis_revision: Revision
    coverage_revision: CoverageReceiptCount
    receipt_count: CoverageReceiptCount
    ordered_receipt_chain_sha256: Digest

    @model_validator(mode="after")
    def shape(self):
        if self.coverage_revision > self.receipt_count:
            raise ValueError("coverage revision cannot exceed receipt count")
        return self


class CoverageReceiptReadRequest(Request):
    deal_id: DealID
    expectation: CoverageReceiptExpectation | None = None


REQUEST_TYPES = {
    "tender_search": SearchRequest,
    "tender_list": ListRequest,
    "tender_get": GetRequest,
    "tender_create": CreateRequest,
    "tender_update": UpdateRequest,
    "tender_analysis_get": AnalysisGetRequest,
    "tender_analysis_update": AnalysisUpdateRequest,
    "tender_analysis_prefill": PrefillRequest,
    "tender_history": HistoryRequest,
    "tender_archive": ArchiveRequest,
    "tender_restore": ArchiveRequest,
    "tender_market_candidates": MarketCandidatesRequest,
    "tender_source_documents": SourceDocumentsRequest,
    COVERAGE_RECEIPT_READ_OPERATION: CoverageReceiptReadRequest,
}

WRITES = frozenset(
    {
        "tender_create",
        "tender_update",
        "tender_analysis_update",
        "tender_analysis_prefill",
        "tender_archive",
        "tender_restore",
    }
)

_DESCRIPTIONS = {
    "tender_search": "Search the authenticated owner's actual register or typed analysis; not a market search.",
    "tender_list": "List the authenticated owner's tenders, bounded by cursor.",
    "tender_get": "Read one exact owner tender by deal ID.",
    "tender_create": "Register an owner-reported tender; duplicate or ambiguous identity is held.",
    "tender_update": "Amend owner facts, participation, decision or outcome with optimistic revision.",
    "tender_analysis_get": "Read a granular analysis card and its typed catalogue; unknown is not zero.",
    "tender_analysis_update": "Set or explicitly clear an owner override; not an extraction or official fact.",
    "tender_analysis_prefill": "Apply a qualified immutable source-analysis bundle or explicit structured interpretation with exact admitted source refs; never fetch or call AI.",
    "tender_history": "Read bounded registry and analysis audit metadata.",
    "tender_archive": "Soft archive an identified owner tender with reason and revision.",
    "tender_restore": "Restore an archived owner tender with reason and revision.",
    "tender_market_candidates": "Read only admitted DTR market candidates, with dated finite coverage; no new source request.",
    "tender_source_documents": "Read the inventory or bounded public-source extracts for an exact admitted procedure and source revision; no arbitrary paths or downloads.",
    COVERAGE_RECEIPT_READ_OPERATION: "Read exact authenticated owner/card coverage stream count, revisions, hash commitments and actor equality; no receipt bodies, actor IDs, or writes.",
}


def tool_catalog(*, include_coverage_receipt_readback=False):
    """Default exact legacy catalogue; future read extension separately admitted."""
    if type(include_coverage_receipt_readback) is not bool:
        raise ValueError("exact coverage readback catalogue mode required")
    return [
        {
            "name": name,
            "description": _DESCRIPTIONS[name],
            "inputSchema": model.model_json_schema(),
        }
        for name, model in REQUEST_TYPES.items()
        if include_coverage_receipt_readback or name != COVERAGE_RECEIPT_READ_OPERATION
    ]
