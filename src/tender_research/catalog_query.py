"""Read-only filters over an already admitted finite current projection.

Not an ACL, provider search, or authoritative procurement revision.
No raw payload, source links, owner decisions, or documents are returned.
"""

from __future__ import annotations

import re
from collections import Counter
from collections.abc import Mapping
from datetime import UTC, datetime
from decimal import Decimal, InvalidOperation
from typing import Any, Literal
from urllib.parse import parse_qs, urlsplit

from pydantic import (
    AwareDatetime,
    BaseModel,
    ConfigDict,
    Field,
    field_validator,
    model_validator,
)

from src.tender_research.providers.public_44fz_search import PROCEDURE_CODE_LABELS

Law = Literal["44fz", "223fz", "commercial", "UNKNOWN"]
UnknownField = Literal[
    "law",
    "purchase_method",
    "region",
    "buyer",
    "buyer_inn",
    "price",
    "currency",
    "deadline",
]
UNKNOWN_FIELDS = (
    "law",
    "purchase_method",
    "region",
    "buyer",
    "buyer_inn",
    "price",
    "currency",
    "deadline",
)
MAX_SCOPE = 5000


def _literal(value: Any, limit: int = 512) -> str | None:
    if not isinstance(value, str) or not value.isprintable():
        return None
    value = " ".join(value.split())
    return value if value and len(value) <= limit else None


def _require_literal(value: str) -> str:
    normalized = _literal(value)
    if normalized is None:
        raise ValueError("invalid bounded filter text")
    return normalized


def _law(value: Any) -> Law:
    label = _literal(value, 32)
    if label is None:
        return "UNKNOWN"
    normalized = label.casefold()
    if re.fullmatch(r"44 ?[-‑–]? ?(?:fz|фз)", normalized):
        return "44fz"
    if re.fullmatch(r"223 ?[-‑–]? ?(?:fz|фз)", normalized):
        return "223fz"
    if normalized in {"commercial", "коммерческая закупка", "коммерческая"}:
        return "commercial"
    return "UNKNOWN"


def _currency(value: Any) -> str | None:
    return (
        value.upper()
        if isinstance(value, str) and re.fullmatch(r"[A-Za-z]{3}", value)
        else None
    )


def _amount(value: Any) -> Decimal | None:
    try:
        if isinstance(value, bool) or value is None:
            return None
        result = Decimal(str(value))
        return result if result.is_finite() and 0 <= result <= Decimal("1e15") else None
    except (InvalidOperation, ValueError):
        return None


def _utc(value: Any) -> datetime | None:
    if (
        not isinstance(value, datetime)
        or value.tzinfo is None
        or value.utcoffset() is None
    ):
        return None
    return value.astimezone(UTC)


class CatalogQuery(BaseModel):
    model_config = ConfigDict(
        extra="forbid", frozen=True, revalidate_instances="always"
    )
    laws: tuple[Law, ...] = Field(default=(), max_length=4)
    purchase_methods: tuple[str, ...] = Field(default=(), max_length=50)
    regions: tuple[str, ...] = Field(default=(), max_length=50)
    source: str | None = None
    buyer: str | None = None
    buyer_inn: str | None = None
    text: str | None = None
    currency: str | None = None
    price_from: Decimal | None = None
    price_to: Decimal | None = None
    deadline_from: AwareDatetime | None = None
    deadline_to: AwareDatetime | None = None
    unknown_fields: tuple[UnknownField, ...] = Field(default=(), max_length=8)
    limit: int = Field(default=50, ge=1, le=100, strict=True)
    offset: int = Field(default=0, ge=0, le=MAX_SCOPE, strict=True)

    @field_validator("purchase_methods", "regions")
    @classmethod
    def validate_labels(cls, values):
        labels = tuple(_require_literal(v) for v in values)
        if len({v.casefold() for v in labels}) != len(labels):
            raise ValueError("duplicate filter labels")
        return labels

    @field_validator("source", "buyer", "buyer_inn", "text")
    @classmethod
    def validate_text(cls, value):
        return _require_literal(value) if value is not None else None

    @field_validator("currency")
    @classmethod
    def validate_currency(cls, value):
        if value is not None and _currency(value) is None:
            raise ValueError("invalid currency")
        return _currency(value)

    @field_validator("price_from", "price_to", mode="before")
    @classmethod
    def validate_price_input(cls, value):
        if value is not None and (
            isinstance(value, bool) or not isinstance(value, (str, int, Decimal))
        ):
            raise ValueError("use decimal string, Decimal or integer")
        return value

    @field_validator("deadline_from", "deadline_to", mode="before")
    @classmethod
    def validate_deadline_input(cls, value):
        if value is not None and not isinstance(value, (datetime, str)):
            raise ValueError("use an aware datetime or ISO datetime")
        if isinstance(value, str) and "T" not in value:
            raise ValueError("use an aware ISO datetime")
        return value

    @field_validator("price_from", "price_to")
    @classmethod
    def validate_price(cls, value):
        if value is not None and _amount(value) is None:
            raise ValueError("invalid amount")
        return value

    @model_validator(mode="after")
    def validate_intersections(self):
        if len(set(self.laws)) != len(self.laws) or len(
            set(self.unknown_fields)
        ) != len(self.unknown_fields):
            raise ValueError("duplicate filters")
        if (
            self.price_from is not None or self.price_to is not None
        ) and self.currency is None:
            raise ValueError("price range requires currency")
        if (
            self.price_from is not None
            and self.price_to is not None
            and self.price_from > self.price_to
        ):
            raise ValueError("reversed price range")
        if (
            self.deadline_from is not None
            and self.deadline_to is not None
            and self.deadline_from > self.deadline_to
        ):
            raise ValueError("reversed deadline range")
        used = {
            "law": self.laws,
            "purchase_method": self.purchase_methods,
            "region": self.regions,
            "buyer": self.buyer,
            "buyer_inn": self.buyer_inn,
            "currency": self.currency,
            "price": self.price_from is not None or self.price_to is not None,
            "deadline": self.deadline_from is not None or self.deadline_to is not None,
        }
        if any(used[field] for field in self.unknown_fields):
            raise ValueError("known and unknown filters conflict")
        return self


class CatalogRow(BaseModel):
    model_config = ConfigDict(extra="forbid", frozen=True)
    id: str
    source: str
    external_id: str
    registry_number: str | None
    title: str
    law: Law
    purchase_method: str | None
    region: str | None
    buyer: str | None
    buyer_inn: str | None
    price: Decimal | None
    currency: str | None
    deadline: AwareDatetime | None
    unknown_fields: tuple[UnknownField, ...]
    value_basis: Literal["LEGACY_CURRENT_PROJECTION"] = "LEGACY_CURRENT_PROJECTION"


class CatalogPage(BaseModel):
    model_config = ConfigDict(extra="forbid", frozen=True)
    rows: tuple[CatalogRow, ...]
    scope_count: int
    read_count: int
    missing_count: int
    matched_count: int
    coverage_state: Literal["FINITE_ADMITTED_PROJECTION", "PARTIAL_ADMITTED_PROJECTION"]
    market_coverage: Literal["UNKNOWN"] = "UNKNOWN"
    unknown_counts: dict[str, int]
    facets: dict[str, dict[str, int]]
    limit: int
    offset: int
    has_more: bool


def _bound_public44_method(row: Mapping[str, Any], law: Law) -> str | None:
    # Existing public44 parser stores a native URL procedure code and label in
    # discovery.raw. Reuse only the exact identity-bound observation.
    # The existing 223 projection does not retain purchaseCodeName.
    if law != "44fz" or row["source"] != "eis":
        return None
    registry = row["registry_number"]
    if not isinstance(registry, str) or not re.fullmatch(r"[0-9]{19}", registry):
        return None
    if row["external_id"] != registry:
        return None
    if (
        row.get("method_discovery_registry") != registry
        or _law(row.get("method_discovery_law")) != law
    ):
        return None
    if (
        row.get("method_raw_registry") != registry
        or _law(row.get("method_raw_law")) != law
    ):
        return None
    url = row.get("method_card_url")
    if (
        not isinstance(url, str)
        or row.get("method_raw_card_url") != url
        or len(url) > 2048
    ):
        return None
    try:
        parsed = urlsplit(url)
        path = re.fullmatch(
            r"/epz/order/notice/([a-z]{2})[0-9]+/view/common-info\.html", parsed.path
        )
        if (
            parsed.scheme != "https"
            or parsed.netloc != "zakupki.gov.ru"
            or parsed.fragment
            or path is None
            or parse_qs(parsed.query, keep_blank_values=True)
            != {"regNumber": [registry]}
        ):
            return None
    except ValueError:
        return None
    label = PROCEDURE_CODE_LABELS.get(path.group(1))
    return label if label is not None and row.get("method_raw_label") == label else None


def project_catalog_row(row: Mapping[str, Any]) -> CatalogRow:
    law = _law(row["law_type"])
    fields = {
        "law": law,
        "purchase_method": _bound_public44_method(row, law),
        "region": _literal(row["region"]),
        "buyer": _literal(row["customer_name"]),
        "buyer_inn": _literal(row["customer_inn"], 32),
        "price": _amount(row["nmck_amount"]),
        "currency": _currency(row["currency"]),
        "deadline": _utc(row["application_deadline"]),
    }
    return CatalogRow(
        id=row["id"],
        source=row["source"],
        external_id=row["external_id"],
        registry_number=row["registry_number"],
        title=row["title"],
        unknown_fields=tuple(
            k
            for k in UNKNOWN_FIELDS
            if fields[k] is None or (k == "law" and fields[k] == "UNKNOWN")
        ),
        **fields,
    )


def _matches(row: CatalogRow, query: CatalogQuery) -> bool:
    def folded(value):
        return value.casefold() if value is not None else None

    if query.laws and row.law not in query.laws:
        return False
    if query.purchase_methods and folded(row.purchase_method) not in {
        folded(v) for v in query.purchase_methods
    }:
        return False
    if query.regions and folded(row.region) not in {folded(v) for v in query.regions}:
        return False
    if query.source is not None and folded(row.source) != folded(query.source):
        return False
    if query.buyer is not None and (
        row.buyer is None or folded(query.buyer) not in folded(row.buyer)
    ):
        return False
    if query.buyer_inn is not None and row.buyer_inn != query.buyer_inn:
        return False
    if query.text is not None and not any(
        folded(query.text) in folded(value)
        for value in (row.title, row.registry_number, row.external_id)
        if value is not None
    ):
        return False
    if query.currency is not None and row.currency != query.currency:
        return False
    for field in ("price", "deadline"):
        val = getattr(row, field)
        lower = getattr(query, field + "_from")
        upper = getattr(query, field + "_to")
        if lower is not None and (val is None or val < lower):
            return False
        if upper is not None and (val is None or val > upper):
            return False
    return set(query.unknown_fields).issubset(row.unknown_fields)


def _facet(rows: list[CatalogRow], field: str) -> dict[str, int]:
    counts: Counter[str] = Counter()
    labels: dict[str, str] = {}
    for row in rows:
        value = getattr(row, field)
        if value is None or (field == "law" and value == "UNKNOWN"):
            continue
        key = value.casefold()
        counts[key] += 1
        labels[key] = min(labels.get(key, value), value)
    return {labels[k]: counts[k] for k in sorted(counts)}


def build_catalog_page(
    rows: list[CatalogRow], admitted_ids: tuple[str, ...], query: CatalogQuery
) -> CatalogPage:
    # Defense-in-depth: a faulty caller cannot leak extra rows in a page or facets.
    ids = {r.id for r in rows}
    if (
        len(set(admitted_ids)) != len(admitted_ids)
        or len(ids) != len(rows)
        or not ids.issubset(admitted_ids)
    ):
        raise ValueError("projection identity outside admitted scope")
    matched = sorted((r for r in rows if _matches(r, query)), key=lambda r: r.id)
    start = query.offset
    end = start + query.limit
    return CatalogPage(
        rows=tuple(matched[start:end]),
        scope_count=len(admitted_ids),
        read_count=len(rows),
        missing_count=len(admitted_ids) - len(rows),
        matched_count=len(matched),
        coverage_state="FINITE_ADMITTED_PROJECTION"
        if len(rows) == len(admitted_ids)
        else "PARTIAL_ADMITTED_PROJECTION",
        unknown_counts={
            k: sum(k in r.unknown_fields for r in matched) for k in UNKNOWN_FIELDS
        },
        facets={
            k: _facet(matched, k)
            for k in ("law", "purchase_method", "region", "source", "currency")
        },
        limit=query.limit,
        offset=start,
        has_more=end < len(matched),
    )
