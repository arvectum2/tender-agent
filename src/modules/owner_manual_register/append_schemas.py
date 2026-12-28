"""Separate append-only tool request contracts; normal write tools are unchanged."""

from typing import Annotated, Literal

from pydantic import (
    Field,
    StringConstraints,
    field_validator,
    model_serializer,
    model_validator,
)

from .chat_schemas import DealID, Digest, Request, StructuredInterpretation
from .schemas import Facts, Key, Money, Revision, Service, StrictModel, Text


class NewReportedFacts(StrictModel):
    law: Literal["44", "223", "OTHER", "UNKNOWN"]
    reported_procedure_id: Key
    source_url: Text
    reported_source: Key | None = None
    reported_etp_url: Text | None = None
    reported_eis_url: Text | None = None
    service_kind: Service = "UNKNOWN"
    nmc_kopecks: Money | None = None
    notes: Text | None = None

    @field_validator("source_url", "reported_etp_url", "reported_eis_url")
    @classmethod
    def safe_locator(cls, value):
        return Facts.safe_locator(value)


class AppendCreateRequest(Request):
    expected_revision: Literal[0] = 0
    idempotency_key: Key
    title: Text
    customer_name: Text | None = None
    facts: NewReportedFacts


class MissingFields(StrictModel):
    customer_name: Text | None = None
    source_url: Text | None = None
    reported_etp_url: Text | None = None
    reported_eis_url: Text | None = None
    reported_source: Key | None = None
    nmc_kopecks: Money | None = None
    notes: Text | None = None

    @field_validator("source_url", "reported_etp_url", "reported_eis_url")
    @classmethod
    def safe_locator(cls, value):
        return Facts.safe_locator(value)

    @model_validator(mode="after")
    def only_nonnull_fills(self):
        if not self.model_fields_set or any(
            getattr(self, key) is None for key in self.model_fields_set
        ):
            raise ValueError("explicit nonnull missing-field additions required")
        return self


class AppendMissingRequest(Request):
    deal_id: DealID
    expected_revision: Annotated[int, Field(ge=1)]
    idempotency_key: Key
    reason: Text
    fields: MissingFields


PreparedBatchID = Annotated[str, StringConstraints(pattern=r"^prepared:[0-9a-f]{32}$")]


class AppendAnalysisRequest(Request):
    deal_id: DealID
    expected_revision: Revision
    expected_registry_revision: Annotated[int, Field(ge=1)]
    idempotency_key: Key
    interpretation: StructuredInterpretation | None = None
    prepared_batch_id: PreparedBatchID | None = None
    prepared_batch_sha256: Digest | None = None

    @model_validator(mode="after")
    def exact_mode(self):
        direct = self.interpretation is not None
        reference = (
            self.prepared_batch_id is not None
            and self.prepared_batch_sha256 is not None
        )
        if direct == reference or (self.prepared_batch_id is None) != (
            self.prepared_batch_sha256 is None
        ):
            raise ValueError(
                "choose exact direct interpretation or complete prepared reference"
            )
        return self

    @model_serializer(mode="wrap")
    def serialize_compatible(self, handler):
        # Preserve the pre-reference direct request fingerprint exactly.
        result = handler(self)
        if self.interpretation is not None:
            result.pop("prepared_batch_id", None)
            result.pop("prepared_batch_sha256", None)
        else:
            result.pop("interpretation", None)
        return result


APPEND_REQUEST_TYPES = {
    "tender_create_append_only": AppendCreateRequest,
    "tender_add_missing": AppendMissingRequest,
    "tender_analysis_add_unknown": AppendAnalysisRequest,
}
_DESCRIPTIONS = {
    "tender_create_append_only": "Create a new owner-reported neutral tender only; exact duplicates and ambiguity are held, no lifecycle action.",
    "tender_add_missing": "Add explicitly missing owner register facts only; no replacement, clear, identity or lifecycle change. Ambiguity is held.",
    "tender_analysis_add_unknown": "Add qualified INFERRED/UNVERIFIED analysis to never-stored field occurrences only. Use a direct interpretation or an exact registered prepared_batch_id and prepared_batch_sha256 with revisions. Identical assertions are no-op; conflicts held, no lifecycle change.",
}


def append_tool_catalog():
    return [
        {
            "name": name,
            "description": _DESCRIPTIONS[name],
            "inputSchema": model.model_json_schema(),
        }
        for name, model in APPEND_REQUEST_TYPES.items()
    ]
