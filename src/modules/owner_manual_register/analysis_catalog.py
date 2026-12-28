"""Trusted catalog adapter; a request can reference existing field IDs only."""

import hashlib
import json
import re
from collections.abc import Mapping
from dataclasses import dataclass
from decimal import Decimal
from pathlib import Path
from types import MappingProxyType

from .analysis_schemas import FactValue, ValueKind, typed_value


@dataclass(frozen=True, slots=True)
class FieldSpec:
    field_id: str
    kind: str
    group: str | None = None
    unit: str | None = None
    enum_values: tuple[str, ...] = ()
    owner_editable: bool = True
    allow_negative: bool = False
    canonical_projection: str | None = None
    read_only_origin: str | None = None
    filter_ops: tuple[str, ...] = ("STATE", "EQ", "IN")

    def __post_init__(self):
        if (
            not re.fullmatch(r"[a-z][a-z0-9_]*(?:\.[a-z][a-z0-9_]*)+", self.field_id)
            or len(self.field_id) > 100
        ):
            raise ValueError("invalid field identifier")
        if self.kind not in tuple(k.value for k in ValueKind):
            raise ValueError("unsupported catalog kind")
        if self.group is not None and not re.fullmatch(
            r"[a-z][a-z0-9_]{0,63}", self.group
        ):
            raise ValueError("invalid repeated section")
        if (
            type(self.owner_editable) is not bool
            or type(self.allow_negative) is not bool
        ):
            raise ValueError("invalid field policy")
        if self.kind == "ENUM" and (
            not self.enum_values or len(set(self.enum_values)) != len(self.enum_values)
        ):
            raise ValueError("enum requires unique catalog options")
        if self.kind != "ENUM" and self.enum_values:
            raise ValueError("not an enum")

    def validate(self, fact: FactValue):
        if fact.state == "KNOWN":
            typed_value(
                self.kind,
                fact.value,
                enum_values=self.enum_values,
                allow_negative=self.allow_negative,
            )
            if self.unit == "day_of_month" and not 1 <= fact.value <= 31:
                raise ValueError("day_of_month requires 1–31")
            if self.unit == "percent" and not 0 <= Decimal(fact.value) <= 100:
                raise ValueError("percent outside 0–100")


@dataclass(frozen=True, slots=True)
class Catalog:
    version: str
    sha256: str
    fields: Mapping[str, FieldSpec]

    def lookup(self, field_id, item_id):
        if field_id not in self.fields:
            raise ValueError("unknown catalog field")
        f = self.fields[field_id]
        if (f.group is None) != (item_id is None):
            raise ValueError("scalar/repeated item scope mismatch")
        return f


def build_catalog(*, version, raw, expected_sha256, specs):
    """Build from a trusted deployment's hash-pinned catalog bytes, not a request."""
    if (
        type(raw) is not bytes
        or not raw
        or len(raw) > 512 * 1024
        or hashlib.sha256(raw).hexdigest() != expected_sha256
    ):
        raise ValueError("catalog integrity mismatch")
    if not version or len(version) > 128:
        raise ValueError("invalid catalog version")
    entries = tuple(specs)
    if (
        not entries
        or not all(type(x) is FieldSpec for x in entries)
        or len(entries) > 1000
    ):
        raise ValueError("invalid catalog entries")
    by_id = {x.field_id: x for x in entries}
    if len(by_id) != len(entries):
        raise ValueError("duplicate catalog field")
    return Catalog(version, expected_sha256, MappingProxyType(by_id))


CATALOG_SHA256 = "d6be20c906b5acd4f74fcca6d56544430fa92fb85d90c16f8a24611f9cb70eeb"
CATALOG_PATH = (
    Path(__file__).resolve().parents[3]
    / "specs/015-granular-procurement-card/field-catalog.v1.json"
)
OPS = {
    "state": "STATE",
    "eq": "EQ",
    "in": "IN",
    "contains": "CONTAINS",
    "gte": "GE",
    "lte": "LE",
    "between": "BETWEEN",
}


def load_catalog(raw: bytes | None = None):
    if raw is None:
        raw = CATALOG_PATH.read_bytes()
    if hashlib.sha256(raw).hexdigest() != CATALOG_SHA256:
        raise ValueError("exact v1 catalog required")
    data = json.loads(raw)
    if data["schema"] != "ta.procurement-analysis-catalog/1" or data[
        "field_count"
    ] != len(data["fields"]):
        raise ValueError("catalog envelope drift")
    specs = []
    for item in data["fields"]:
        kind = item["type"].upper()
        specs.append(
            FieldSpec(
                field_id=item["id"],
                kind=kind,
                group=item["group"] if item["cardinality"] == "ITEM" else None,
                unit=item.get("unit"),
                enum_values=tuple(item.get("values", [])),
                owner_editable=item["owner_editable"],
                allow_negative=item["id"] == "economics.margin",
                canonical_projection=item.get("canonical_projection"),
                read_only_origin=item.get("read_only_origin"),
                filter_ops=tuple(OPS[k] for k in item["filter_ops"]),
            )
        )
    return build_catalog(
        version=data["catalog_version"],
        raw=raw,
        expected_sha256=CATALOG_SHA256,
        specs=specs,
    )
