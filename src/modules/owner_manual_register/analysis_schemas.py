"""Strict bounded requests for the private owner procurement analysis domain."""

import re
import unicodedata
from datetime import UTC, date, datetime, timedelta
from decimal import Decimal, InvalidOperation
from enum import StrEnum
from typing import Annotated, Any, Literal

from pydantic import BaseModel, ConfigDict, Field, field_validator, model_validator

SHA = Annotated[str, Field(pattern=r"^[0-9a-f]{64}$")]
FIELD_ID = Annotated[
    str, Field(pattern=r"^[a-z][a-z0-9_]*(?:\.[a-z][a-z0-9_]*)+$", max_length=100)
]
ITEM_ID = Annotated[str, Field(pattern=r"^[A-Za-z0-9][A-Za-z0-9_.:-]{0,127}$")]
DECIMAL = re.compile(r"-?(?:0|[1-9][0-9]{0,17})(?:\.[0-9]{1,6})?\Z")
DATE = re.compile(r"\d{4}-\d{2}-\d{2}\Z")
DATETIME = re.compile(
    r"\d{4}-\d{2}-\d{2}T\d{2}:\d{2}:\d{2}(?:\.\d{1,6})?(?:Z|[+-]\d{2}:\d{2})\Z"
)


def safe_text(value, maximum=4096):
    if type(value) is not str or not value.strip() or len(value.encode()) > maximum:
        raise ValueError("empty or oversized text")
    if any(unicodedata.category(c).startswith("C") and c not in "\n\t" for c in value):
        raise ValueError("invalid text controls")
    return value


class StrictModel(BaseModel):
    model_config = ConfigDict(extra="forbid", strict=True, frozen=True)


class FactState(StrEnum):
    KNOWN = "KNOWN"
    UNKNOWN = "UNKNOWN"
    NOT_APPLICABLE = "NOT_APPLICABLE"
    CONFLICT = "CONFLICT"


class ValueKind(StrEnum):
    TEXT = "TEXT"
    ID = "ID"
    URI = "URI"
    BOOLEAN = "BOOLEAN"
    INTEGER = "INTEGER"
    DECIMAL = "DECIMAL"
    MONEY = "MONEY"
    DATE = "DATE"
    DATETIME = "DATETIME"
    ENUM = "ENUM"


def utc_text(value):
    if (
        type(value) is not str
        or not DATETIME.fullmatch(value)
        or value.endswith("-00:00")
    ):
        raise ValueError("explicit UTC observation required")
    dt = datetime.fromisoformat(value)
    if dt.utcoffset() != timedelta(0):
        raise ValueError("observation clock must be UTC")
    return dt.isoformat().replace("+00:00", "Z")


class EvidenceRef(StrictModel):
    kind: Literal["SOURCE_DOCUMENT", "SOURCE_RECORD", "OWNER_ATTESTATION", "DERIVATION"]
    ref_id: ITEM_ID
    artifact_sha256: SHA | None = None
    locator: Annotated[str | None, Field(max_length=512)] = None
    source_revision: SHA | None = None
    observed_at_utc: str
    derivation_rule: Annotated[str | None, Field(max_length=128)] = None
    parent_assertion_ids: Annotated[list[ITEM_ID], Field(max_length=16)] = Field(
        default_factory=list
    )

    @field_validator("observed_at_utc")
    @classmethod
    def validate_clock(cls, value):
        return utc_text(value)

    @model_validator(mode="after")
    def validate_ref(self):
        if self.locator is not None:
            safe_text(self.locator, 512)
            if (
                "\n" in self.locator
                or "\t" in self.locator
                or "://" in self.locator
                or self.locator.startswith("/")
                or "\\" in self.locator
                or "%" in self.locator
                or ".." in self.locator.split("/")
            ):
                raise ValueError(
                    "use bounded relative evidence locator, not path or URL"
                )
        if self.kind in ("SOURCE_DOCUMENT", "SOURCE_RECORD"):
            if not all((self.artifact_sha256, self.locator, self.source_revision)):
                raise ValueError(
                    "source evidence needs exact original, revision and locator"
                )
        elif self.kind == "DERIVATION":
            if (
                not self.derivation_rule
                or not self.parent_assertion_ids
                or len(set(self.parent_assertion_ids)) != len(self.parent_assertion_ids)
            ):
                raise ValueError("derivation needs rule and unique parent assertions")
            safe_text(self.derivation_rule, 128)
        if self.kind != "DERIVATION" and (
            self.derivation_rule is not None or self.parent_assertion_ids
        ):
            raise ValueError("unexpected derivation metadata")
        return self


class FactValue(StrictModel):
    # JSON value is validated against the pinned field's kind, not coerced.
    state: Literal["KNOWN", "UNKNOWN", "NOT_APPLICABLE", "CONFLICT"]
    value: Any = None

    @model_validator(mode="after")
    def value_matches_state(self):
        if (self.state == "KNOWN") != (self.value is not None):
            raise ValueError("known requires value; non-known requires null")
        return self


class Assertion(StrictModel):
    assertion_id: ITEM_ID
    origin: Literal["DECLARED", "INFERRED"]
    state: Literal["KNOWN", "UNKNOWN", "NOT_APPLICABLE"]
    value: Any = None
    verification: Literal["VERIFIED", "UNVERIFIED"]
    evidence_refs: Annotated[list[EvidenceRef], Field(min_length=1, max_length=16)]
    source_revision: SHA
    observed_at_utc: str
    note: Annotated[str | None, Field(max_length=1024)] = None

    @property
    def fact(self):
        return FactValue(state=self.state, value=self.value)

    @property
    def verified(self):
        return self.verification == "VERIFIED"

    @field_validator("observed_at_utc")
    @classmethod
    def validate_clock(cls, value):
        return utc_text(value)

    @model_validator(mode="after")
    def shape(self):
        _ = self.fact
        if self.origin == "INFERRED" and self.verified:
            raise ValueError("inference is not verified declared evidence")
        if self.note is not None:
            safe_text(self.note, 1024)
        if len({e.ref_id for e in self.evidence_refs}) != len(self.evidence_refs):
            raise ValueError("duplicate evidence IDs")
        if any(
            e.kind == "OWNER_ATTESTATION"
            or e.source_revision not in (None, self.source_revision)
            or datetime.fromisoformat(e.observed_at_utc)
            > datetime.fromisoformat(self.observed_at_utc)
            for e in self.evidence_refs
        ):
            raise ValueError("extraction evidence revision/clock/origin mismatch")
        if self.verified and not any(
            e.kind in ("SOURCE_DOCUMENT", "SOURCE_RECORD") for e in self.evidence_refs
        ):
            raise ValueError(
                "verified declaration requires actual bound source evidence"
            )
        return self


class AnalysisCommand(StrictModel):
    deal_id: Annotated[str, Field(min_length=1, max_length=32)]
    expected_revision: Annotated[int, Field(ge=0)]
    expected_registry_revision: Annotated[int, Field(ge=1)] | None = None
    source_batch_id: ITEM_ID | None = None
    source_batch_sha256: SHA | None = None
    idempotency_key: Annotated[str, Field(min_length=1, max_length=128)]
    operation: Literal["SET_OVERRIDE", "CLEAR_OVERRIDE", "REPLACE_EXTRACTION"]
    field_id: FIELD_ID
    item_id: ITEM_ID | None = None
    fact: FactValue | None = None
    assertions: Annotated[list[Assertion] | None, Field(max_length=64)] = None
    reason: Annotated[str, Field(min_length=1, max_length=1024)]
    evidence_refs: Annotated[list[EvidenceRef], Field(max_length=16)] = Field(
        default_factory=list
    )

    @model_validator(mode="after")
    def operation_shape(self):
        if (self.source_batch_id is None) != (self.source_batch_sha256 is None) or (
            self.source_batch_id is not None and self.operation != "REPLACE_EXTRACTION"
        ):
            raise ValueError("source batch identity applies only to exact extraction")
        for text in (self.deal_id, self.idempotency_key, self.reason):
            safe_text(text)
        if self.operation == "SET_OVERRIDE":
            if (
                self.fact is None
                or self.fact.state == "CONFLICT"
                or self.assertions is not None
            ):
                raise ValueError("override requires one explicit fact")
        elif self.operation == "CLEAR_OVERRIDE":
            if (
                self.fact is not None
                or self.assertions is not None
                or self.evidence_refs
            ):
                raise ValueError("clear is explicit and cannot contain replacement")
        elif self.fact is not None or self.assertions is None or self.evidence_refs:
            raise ValueError("extraction requires a bounded assertion set")
        return self


class FilterPredicate(StrictModel):
    field_id: FIELD_ID
    operator: Literal["STATE", "EQ", "IN", "LE", "GE", "BETWEEN", "CONTAINS"]
    value: Any
    include_inferred: bool = False
    unit: Annotated[str | None, Field(max_length=128)] = None

    @model_validator(mode="after")
    def shape(self):
        if self.operator == "STATE" and self.value not in tuple(
            x.value for x in FactState
        ):
            raise ValueError("unknown fact state")
        return self


class FilterQuery(StrictModel):
    criteria: Annotated[list[FilterPredicate], Field(max_length=32)] = Field(
        default_factory=list
    )
    include_archived: bool = False
    limit: Annotated[int, Field(ge=1, le=500)] = 100
    after_deal_id: Annotated[str | None, Field(max_length=32)] = None
    sort_field_id: FIELD_ID | None = None
    sort_descending: bool = False
    sort_unit: Annotated[str | None, Field(max_length=128)] = None
    sort_currency: Annotated[str | None, Field(pattern=r"^[A-Z]{3}$")] = None

    @model_validator(mode="after")
    def sort_shape(self):
        if self.sort_field_id is None and (
            self.sort_descending
            or self.sort_unit is not None
            or self.sort_currency is not None
        ):
            raise ValueError("sort options need a field")
        return self


def typed_value(kind, value, *, enum_values=(), allow_negative=False):
    """Return original JSON-safe exact value; reject coercion/nonfinite values."""
    if kind == "TEXT":
        return safe_text(value, 2048)
    if kind == "ID":
        if any(c.isspace() for c in safe_text(value, 128)):
            raise ValueError("ID contains whitespace")
        return value
    if kind == "URI":
        from .schemas import Facts

        return Facts.safe_locator(safe_text(value, 2048))
    if kind == "BOOLEAN":
        if type(value) is not bool:
            raise ValueError("boolean required")
    elif kind == "INTEGER":
        if (
            type(value) is not int
            or abs(value) > 10**18
            or (not allow_negative and value < 0)
        ):
            raise ValueError("bounded integer required")
    elif kind == "DECIMAL":
        if type(value) is not str or not DECIMAL.fullmatch(value):
            raise ValueError("exact decimal string required")
        try:
            if not Decimal(value).is_finite() or (
                not allow_negative and Decimal(value) < 0
            ):
                raise ValueError("finite bounded decimal required")
        except InvalidOperation as exc:
            raise ValueError("invalid decimal") from exc
        n = Decimal(value)
        if n == 0:
            return "0"
        out = format(n, "f")
        return out.rstrip("0").rstrip(".") if "." in out else out
    elif kind == "MONEY":
        if (
            type(value) is not dict
            or set(value) != {"minor", "currency"}
            or type(value["minor"]) is not int
            or abs(value["minor"]) > 10**18
            or (not allow_negative and value["minor"] < 0)
            or type(value["currency"]) is not str
            or not re.fullmatch(r"[A-Z]{3}", value["currency"])
        ):
            raise ValueError("exact money minor units and currency required")
    elif kind == "DATE":
        if type(value) is not str or not DATE.fullmatch(value):
            raise ValueError("ISO calendar date required")
        date.fromisoformat(value)
    elif kind == "DATETIME":
        if (
            type(value) is not str
            or not DATETIME.fullmatch(value)
            or value.endswith("-00:00")
        ):
            raise ValueError("explicit offset datetime required")
        dt = datetime.fromisoformat(value)
        if dt.utcoffset() is None or abs(dt.utcoffset()) > timedelta(hours=14):
            raise ValueError("offset required")
        return dt.astimezone(UTC).isoformat().replace("+00:00", "Z")
    elif kind == "ENUM":
        if type(value) is not str or value not in enum_values:
            raise ValueError("value outside catalog enum")
    else:
        raise ValueError("unsupported field kind")
    return value
