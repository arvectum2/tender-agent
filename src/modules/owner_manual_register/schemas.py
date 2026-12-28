"""Strict owner commands; neither organization nor authentication is a body field."""

import re
from datetime import UTC, date, datetime, time, timedelta
from typing import Annotated, Literal
from unicodedata import category
from urllib.parse import parse_qsl, unquote, urlsplit

from pydantic import (
    BaseModel,
    ConfigDict,
    Field,
    StrictBool,
    StrictInt,
    StringConstraints,
    field_validator,
    model_validator,
)

Key = Annotated[
    str, StringConstraints(min_length=1, max_length=128, strip_whitespace=True)
]
Text = Annotated[
    str, StringConstraints(min_length=1, max_length=2048, strip_whitespace=True)
]
Money = Annotated[StrictInt, Field(ge=1, le=10**15)]
Revision = Annotated[StrictInt, Field(ge=0)]
Place = Annotated[StrictInt, Field(ge=1, le=1000000)]
Decision = Literal["UNDECIDED", "GO", "NO_GO", "DEFER"]
Outcome = Literal[
    "PENDING", "WON", "LOST", "SECOND_PLACE", "REJECTED", "CANCELLED", "WITHDRAWN"
]
Service = Literal["WEB_MAINTENANCE", "OTHER", "UNKNOWN"]


class StrictModel(BaseModel):
    model_config = ConfigDict(extra="forbid", strict=True)


class SourceIdentity(StrictModel):
    authority_id: Key | None = None
    namespace: Key | None = None
    native_id: Key | None = None
    lot_id: Key | None = None
    lot_confirmed: StrictBool = False
    manual_id: Key | None = None

    @model_validator(mode="after")
    def exclusive_identity(self):
        source = (self.authority_id, self.namespace, self.native_id)
        if self.manual_id:
            if any(source) or self.lot_id or self.lot_confirmed:
                raise ValueError("manual identity cannot assert source identity")
        elif not all(source) or not self.lot_confirmed:
            raise ValueError(
                "source identity needs authority, namespace, ID and confirmed lot/no-lot"
            )
        return self


class LegacyOrigin(StrictModel):
    snapshot_sha256: Annotated[str, StringConstraints(pattern=r"^[0-9a-f]{64}$")]
    sheet_key: Key
    row_number: Annotated[StrictInt, Field(ge=1, le=1048576)]


class OwnerResultEvidence(StrictModel):
    """Owner attestation of a published result, not independently verified proof."""

    stage: Literal["PUBLISHED_RANKING", "FINAL_PROTOCOL", "PUBLISHED_WINNER_RESULT"]
    reference: Annotated[
        str, StringConstraints(min_length=1, max_length=512, strip_whitespace=True)
    ]
    reported_source_revision: Key | None = None
    result_at_utc: datetime | None = None
    result_date: date | None = None

    @field_validator("reference", "reported_source_revision")
    @classmethod
    def safe_reference(cls, value):
        if value is not None:
            if any(category(c).startswith("C") for c in value):
                raise ValueError("result reference controls")
            if "://" in value:
                Facts.safe_locator(value)
        return value

    @field_validator("result_at_utc")
    @classmethod
    def result_clock(cls, value):
        if value is not None:
            if value.utcoffset() is None:
                raise ValueError("result timestamp must include offset")
            return value.astimezone(UTC)
        return value

    @model_validator(mode="after")
    def exact_precision(self):
        if self.result_at_utc is not None and self.result_date is not None:
            raise ValueError("choose exact result instant or date-only")
        return self


class RecordRanking(StrictModel):
    """Partial correction of independently reported placement and competitor result."""

    owner_place: Place | None = None
    owner_place_evidence: OwnerResultEvidence | None = None
    competitor_winner_kopecks: Money | None = None
    competitor_winner_evidence: OwnerResultEvidence | None = None

    @model_validator(mode="after")
    def explicit_result_pairs(self):
        if not self.model_fields_set:
            raise ValueError(
                "at least one exact reported result or correction required"
            )
        for value_field, evidence_field in (
            ("owner_place", "owner_place_evidence"),
            ("competitor_winner_kopecks", "competitor_winner_evidence"),
        ):
            if value_field in self.model_fields_set:
                value = getattr(self, value_field)
                evidence = getattr(self, evidence_field)
                if value is not None and evidence is None:
                    raise ValueError(
                        "reported result requires exact published-stage attestation"
                    )
                if value is None and evidence is not None:
                    raise ValueError("cleared result cannot assert new evidence")
        return self


class Facts(StrictModel):
    identity: SourceIdentity
    law: Literal["44", "223", "OTHER", "UNKNOWN"]
    legacy_origin: LegacyOrigin | None = None
    source_url: Text | None = None
    reported_etp_url: Text | None = None
    reported_eis_url: Text | None = None
    reported_procedure_id: Key | None = None
    reported_source: Key | None = None
    reported_lot: Key | None = None
    reported_contract_state: Literal["SIGNED", "EXECUTION"] | None = None
    reported_contract_kopecks: Money | None = None
    service_kind: Service = "UNKNOWN"
    nmc_kopecks: Money | None = None
    offer_kopecks: Money | None = None
    award_kopecks: Money | None = None
    owner_place: Place | None = None
    owner_place_evidence: OwnerResultEvidence | None = None
    competitor_winner_kopecks: Money | None = None
    competitor_winner_evidence: OwnerResultEvidence | None = None
    submitted: StrictBool = False
    submitted_at_utc: datetime | None = None
    submitted_date: date | None = None
    owner_decision: Decision = "UNDECIDED"
    owner_outcome: Outcome = "PENDING"
    outcome_at_utc: datetime | None = None
    outcome_date: date | None = None
    complaint_status: Text | None = None
    notes: Text | None = None

    @field_validator("source_url", "reported_etp_url", "reported_eis_url")
    @classmethod
    def safe_locator(cls, value):
        if value is not None:
            parsed = urlsplit(value)
            decoded = unquote(value, errors="strict")
            if (
                parsed.scheme != "https"
                or not parsed.hostname
                or parsed.username is not None
                or parsed.password is not None
                or parsed.port not in {None, 443}
                or "%" in decoded
                or re.search(r"%(?![0-9a-fA-F]{2})", value)
                or parsed.fragment
                or any(
                    c.isspace() or c == chr(92) or category(c).startswith("C")
                    for c in decoded
                )
            ):
                raise ValueError(
                    "only stable HTTPS source locators without credentials or controls"
                )
            for key, _value in parse_qsl(parsed.query, keep_blank_values=True):
                if re.search(
                    r"token|auth|signature|session|credential|secret|password|api.?key|access|^sig$|^key$",
                    key,
                    re.IGNORECASE,
                ):
                    raise ValueError("credential-like source locator query")
        return value

    @field_validator("submitted_at_utc", "outcome_at_utc")
    @classmethod
    def utc(cls, value):
        if value is not None:
            if value.utcoffset() is None:
                raise ValueError("timestamp must include offset")
            return value.astimezone(UTC)
        return value

    @model_validator(mode="after")
    def chronology(self):
        if self.identity.native_id:
            ns = self.identity.namespace.lower()
            regimes = [
                law
                for law in ("44", "223")
                if re.search(r"(?:^|[-_:/\.])" + law + r"(?:fz|фз)?(?:$|[-_:/\.])", ns)
            ]
            if self.law in {"44", "223"} and regimes != [self.law]:
                raise ValueError("confirmed source namespace must bind the exact law")
            if len(regimes) > 1 or (self.law == "OTHER" and regimes):
                raise ValueError("ambiguous source law namespace")

        if (self.submitted_at_utc or self.submitted_date) and not self.submitted:
            raise ValueError("date without submission")
        if (
            self.owner_outcome in {"WON", "LOST", "SECOND_PLACE", "REJECTED"}
            and not self.submitted
        ):
            raise ValueError("outcome requires owner-attested submission")
        if (
            self.outcome_at_utc or self.outcome_date
        ) and self.owner_outcome == "PENDING":
            raise ValueError("date without outcome")
        if (
            self.submitted_at_utc
            and self.outcome_at_utc
            and self.outcome_at_utc < self.submitted_at_utc
        ):
            raise ValueError("outcome before submission")
        if (
            self.submitted_at_utc
            and self.submitted_date
            or self.outcome_at_utc
            and self.outcome_date
        ):
            raise ValueError("choose exact UTC instant or owner date-only, not both")
        if (
            self.submitted_date
            and self.outcome_date
            and self.outcome_date < self.submitted_date
        ):
            raise ValueError("outcome before submission")
        if self.award_kopecks is not None and self.owner_outcome != "WON":
            raise ValueError("award amount requires won outcome")
        if (self.owner_place is None) != (self.owner_place_evidence is None):
            raise ValueError(
                "owner place and published ranking evidence must accompany each other"
            )
        if (self.competitor_winner_kopecks is None) != (
            self.competitor_winner_evidence is None
        ):
            raise ValueError(
                "competitor winner price and published result evidence must accompany each other"
            )
        if self.owner_place is not None:
            if not self.submitted or self.owner_place_evidence.stage not in {
                "PUBLISHED_RANKING",
                "FINAL_PROTOCOL",
            }:
                raise ValueError(
                    "exact owner ranking requires owner-attested submission and published ranking stage"
                )
            rank = self.owner_place_evidence
            if (
                self.submitted_at_utc
                and rank.result_at_utc
                and rank.result_at_utc < self.submitted_at_utc
            ):
                raise ValueError("ranking before submission")
            if (
                self.submitted_date
                and rank.result_date
                and rank.result_date < self.submitted_date
            ):
                raise ValueError("ranking before submission")
            # A date-only fact has no assumed timezone. Its possible UTC
            # interval runs from local midnight minus 14h (inclusive) to
            # next local midnight plus 14h (exclusive). Reject only proven
            # ordering contradictions across mixed precision.
            if (
                self.submitted_date
                and rank.result_at_utc
                and rank.result_at_utc
                - datetime.combine(self.submitted_date, time.min, tzinfo=UTC)
                < -timedelta(hours=14)
            ):
                raise ValueError("ranking before submission")
            if (
                self.submitted_at_utc
                and rank.result_date
                and self.submitted_at_utc
                - datetime.combine(rank.result_date, time.min, tzinfo=UTC)
                >= timedelta(hours=38)
            ):
                raise ValueError("ranking before submission")
        if (
            self.competitor_winner_evidence is not None
            and self.competitor_winner_evidence.stage
            not in {"FINAL_PROTOCOL", "PUBLISHED_WINNER_RESULT"}
        ):
            raise ValueError(
                "competitor winner price requires published winner result, not interim rank"
            )
        # Rank/outcome may refer to distinct protocol stages; no inferred
        # placement, win, own award, or deletion when later outcome changes.
        return self


class Create(StrictModel):
    title: Text
    customer_name: Text | None = None
    facts: Facts
    attach_deal_id: Key | None = None
    request_awm_prepare: Literal[False] = False


class Edit(StrictModel):
    title: Text | None = None
    customer_name: Text | None = None
    source_url: Text | None = None
    reported_etp_url: Text | None = None
    reported_eis_url: Text | None = None
    reported_procedure_id: Key | None = None
    reported_source: Key | None = None
    reported_lot: Key | None = None
    reported_contract_state: Literal["SIGNED", "EXECUTION"] | None = None
    reported_contract_kopecks: Money | None = None
    service_kind: Service | None = None
    nmc_kopecks: Money | None = None
    complaint_status: Text | None = None
    notes: Text | None = None


class Submit(StrictModel):
    submitted_at_utc: datetime | None = None
    submitted_date: date | None = None
    offer_kopecks: Money | None = None


class RecordOutcome(StrictModel):
    owner_outcome: Outcome
    outcome_at_utc: datetime | None = None
    outcome_date: date | None = None
    award_kopecks: Money | None = None

    ranking: RecordRanking | None = None


class RecordDecision(StrictModel):
    owner_decision: Decision


class Command(StrictModel):
    operation: Literal[
        "CREATE",
        "EDIT",
        "RECORD_SUBMITTED",
        "RETRACT_SUBMISSION",
        "REQUEST_AWM_PREPARE",
        "RECORD_DECISION",
        "RECORD_OUTCOME",
        "RECORD_RANKING",
        "ARCHIVE",
        "RESTORE",
    ]
    deal_id: Key | None = None
    expected_revision: Revision
    idempotency_key: Key
    correction_reason: Text | None = None
    evidence_ref: Key | None = None
    create: Create | None = None
    edit: Edit | None = None
    submit: Submit | None = None
    decision: RecordDecision | None = None
    outcome: RecordOutcome | None = None
    ranking: RecordRanking | None = None

    @model_validator(mode="after")
    def exact_payload(self):
        fields = {
            "CREATE": "create",
            "EDIT": "edit",
            "RECORD_SUBMITTED": "submit",
            "RECORD_DECISION": "decision",
            "RECORD_OUTCOME": "outcome",
            "RECORD_RANKING": "ranking",
        }
        expected = fields.get(self.operation)
        actual = {
            field for field in fields.values() if getattr(self, field) is not None
        }
        if actual != ({expected} if expected else set()):
            raise ValueError("wrong operation payload")
        if (
            self.ranking is not None
            or (self.outcome is not None and self.outcome.ranking is not None)
        ) and not self.correction_reason:
            raise ValueError("reported ranking/result update requires audit reason")
        if self.operation == "CREATE":
            if self.deal_id is not None or self.expected_revision != 0:
                raise ValueError("CREATE starts revision zero")
        elif not self.deal_id or self.expected_revision == 0:
            raise ValueError("existing deal and revision required")
        return self
