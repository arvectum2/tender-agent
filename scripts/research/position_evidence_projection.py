"""Inactive TA-014-T06 position projection from already extracted literals.

Reuse source extraction / DP / decoder outputs; this is not another decoder.
Source identity, revision and inventory are opaque future shared evidence pins,
not verified merely because the hashes are well-formed. No I/O, formulas,
product equivalence, owner capability, monetary defaults or runtime admission.
"""

import hashlib
import json
import re
import unicodedata
from dataclasses import dataclass
from decimal import Decimal
from enum import StrEnum

_SHA = re.compile(r"[0-9a-f]{64}\Z")
_CELL = re.compile(r"([A-Z]{1,3})([1-9][0-9]{0,6})\Z")
MAX_ROWS = 100000
MAX_PARTS = 3000


def _pin(x: str) -> None:
    if type(x) is not str or not _SHA.fullmatch(x):
        raise ValueError("invalid evidence pin")


def _text(x: str, limit: int = 4096) -> None:
    if type(x) is not str or not x.strip() or len(x.encode("utf-8")) > limit:
        raise ValueError("missing or overlong source literal")
    if any(unicodedata.category(c).startswith("C") and c not in "\n\t" for c in x):
        raise ValueError("invalid source control character")


def _ident(x: str) -> None:
    _text(x, 256)
    if any(unicodedata.category(c).startswith("C") for c in x) or x != x.strip():
        raise ValueError("invalid source locator")


def _positive(x: int) -> None:
    if type(x) is not int or not 0 < x <= 1048576:
        raise ValueError("invalid source ordinal")


class SourceLayout(StrEnum):
    XLSX = "XLSX"
    PDF = "PDF"
    DOCX = "DOCX"
    IN_CARD = "IN_CARD"


class ValueState(StrEnum):
    LITERAL = "LITERAL"
    NOT_PUBLISHED = "NOT_PUBLISHED"
    UNREADABLE = "UNREADABLE"
    FORMULA_UNVERIFIED = "FORMULA_UNVERIFIED"
    OCR_UNRESOLVED = "OCR_UNRESOLVED"
    OCR_REVIEWED = "OCR_REVIEWED"


class Field(StrEnum):
    NAME = "NAME"
    QUANTITY = "QUANTITY"
    UNIT = "UNIT"
    UNIT_PRICE = "UNIT_PRICE"
    LINE_TOTAL = "LINE_TOTAL"
    CURRENCY = "CURRENCY"
    CODE = "CODE"
    CODE_NAMESPACE = "CODE_NAMESPACE"
    CODE_VERSION = "CODE_VERSION"
    ARTICLE = "ARTICLE"
    MANUFACTURER = "MANUFACTURER"
    MODEL = "MODEL"
    ANALOG_TERMS = "ANALOG_TERMS"
    ATTRIBUTES = "ATTRIBUTES"


class NumberFormat(StrEnum):
    UNKNOWN = "UNKNOWN"
    DOT_DECIMAL = "DOT_DECIMAL"
    COMMA_DECIMAL = "COMMA_DECIMAL"


@dataclass(frozen=True, slots=True)
class RowBinding:
    source_identity_sha256: str
    notice_revision_sha256: str
    inventory_sha256: str
    document_id: str
    original_sha256: str
    derived_sha256: str
    member_sha256: str | None
    layout: SourceLayout
    part_id: str
    part_sha256: str
    row: int
    page: int | None = None

    def __post_init__(self):
        for x in (
            self.source_identity_sha256,
            self.notice_revision_sha256,
            self.inventory_sha256,
            self.original_sha256,
            self.derived_sha256,
        ):
            _pin(x)
        if self.member_sha256 is not None:
            _pin(self.member_sha256)
        _ident(self.document_id)
        _ident(self.part_id)
        _pin(self.part_sha256)
        _positive(self.row)
        if type(self.layout) is not SourceLayout:
            raise ValueError("invalid source layout")
        if self.layout is SourceLayout.PDF:
            _positive(self.page)
        elif self.page is not None:
            raise ValueError("page not attributable to layout")

    @property
    def part_binding_sha256(self) -> str:
        """Position-independent private binding of this document/page/member."""
        payload = (
            self.source_identity_sha256,
            self.notice_revision_sha256,
            self.inventory_sha256,
            self.document_id,
            self.original_sha256,
            self.derived_sha256,
            self.member_sha256,
            self.layout.value,
            self.part_id,
            self.part_sha256,
            self.page,
        )
        return hashlib.sha256(
            json.dumps(payload, ensure_ascii=False, separators=(",", ":")).encode()
        ).hexdigest()


@dataclass(frozen=True, slots=True)
class CellObservation:
    field: Field
    raw: str | None
    locator: str
    state: ValueState = ValueState.LITERAL
    number_format: NumberFormat = NumberFormat.UNKNOWN
    header_locator: str | None = None
    ocr_confidence: Decimal | None = None
    ocr_calibration_sha256: str | None = None
    ocr_review_sha256: str | None = None

    def __post_init__(self):
        if (
            type(self.field) is not Field
            or type(self.state) is not ValueState
            or type(self.number_format) is not NumberFormat
        ):
            raise ValueError("invalid observation type")
        _ident(self.locator)
        if self.header_locator is not None:
            _ident(self.header_locator)
        if self.raw is not None:
            _text(self.raw)
        if (
            self.state
            in (
                ValueState.LITERAL,
                ValueState.OCR_REVIEWED,
                ValueState.FORMULA_UNVERIFIED,
            )
            and self.raw is None
        ):
            raise ValueError("missing raw observation")
        if self.state is ValueState.NOT_PUBLISHED and self.raw is not None:
            raise ValueError("missing observation cannot carry value")
        if (
            self.raw is not None
            and self.raw.lstrip().startswith("=")
            and self.state is not ValueState.FORMULA_UNVERIFIED
        ):
            raise ValueError("formula must remain unverified")
        ocr = self.state in (ValueState.OCR_UNRESOLVED, ValueState.OCR_REVIEWED)
        if self.ocr_confidence is not None and (
            not ocr
            or type(self.ocr_confidence) is not Decimal
            or not self.ocr_confidence.is_finite()
            or not Decimal(0) <= self.ocr_confidence <= Decimal(1)
        ):
            raise ValueError("OCR confidence must be finite on declared unit interval")
        if self.ocr_calibration_sha256 is not None:
            if not ocr:
                raise ValueError("unexpected OCR calibration")
            _pin(self.ocr_calibration_sha256)
        if self.state is ValueState.OCR_REVIEWED:
            if self.ocr_confidence is None:
                raise ValueError("reviewed OCR lacks reported confidence")
            _pin(self.ocr_calibration_sha256)
            _pin(self.ocr_review_sha256)
        elif self.ocr_review_sha256 is not None:
            raise ValueError("unexpected OCR review pin")

    @property
    def usable(self) -> bool:
        return self.state in (ValueState.LITERAL, ValueState.OCR_REVIEWED)


# Existing legacy supplier unit aliases are safe in their original context;
# this subset only aliases explicit as-published units, never assumes unknown.
_UNITS = {
    "шт": "шт",
    "шт.": "шт",
    "штука": "шт",
    "штук": "шт",
    "м": "м",
    "м.": "м",
    "пог.м": "м",
    "пог.м.": "м",
    "комп": "компл",
    "компл": "компл",
    "комплект": "компл",
    "ед": "ед.",
    "ед.": "ед.",
    "кг": "кг",
    "килограмм": "кг",
    "г": "г",
    "грамм": "г",
    "мл": "мл",
    "миллилитр": "мл",
    "упак": "упак",
    "упаковка": "упак",
    "коробка": "короб",
    "короб": "короб",
}
_CURRENCIES = {
    "руб": "RUB",
    "руб.": "RUB",
    "₽": "RUB",
    "RUB": "RUB",
    "USD": "USD",
    "EUR": "EUR",
    "CNY": "CNY",
}


def _number(o: CellObservation | None, *, positive: bool) -> Decimal | None:
    if o is None or not o.usable:
        return None
    raw = o.raw.strip()
    if len(raw) > 64:
        return None
    # No permissive stripping or old quantity=1 fallback. Absent locale
    # admits digits only. Explicit grouping must be consistent triplets.
    if o.number_format is NumberFormat.UNKNOWN:
        if not re.fullmatch(r"[0-9]+", raw):
            return None
    else:
        sep = "." if o.number_format is NumberFormat.DOT_DECIMAL else ","
        pattern = (
            r"(?:[0-9]+|[0-9]{1,3}([ \u00a0\u202f])[0-9]{3}(?:\1[0-9]{3})*)(?:"
            + re.escape(sep)
            + r"[0-9]+)?"
        )
        if not re.fullmatch(pattern, raw):
            return None
        raw = (
            raw.replace(" ", "")
            .replace(chr(0xA0), "")
            .replace(chr(0x202F), "")
            .replace(sep, ".")
        )
    n = Decimal(raw)
    return n if n.is_finite() and (n > 0 if positive else n >= 0) else None


def _cell_ref(ref: str) -> tuple[int, int]:
    m = _CELL.fullmatch(ref)
    if m is None:
        raise ValueError("invalid XLSX cell reference")
    col = 0
    for ch in m.group(1):
        col = col * 26 + ord(ch) - ord("A") + 1
    row = int(m.group(2))
    if col > 16384 or row > 1048576:
        raise ValueError("XLSX cell outside workbook dimensions")
    return col, row


def _check_cells(binding: RowBinding, fields: tuple[CellObservation, ...]) -> None:
    if binding.layout is not SourceLayout.XLSX:
        return
    for f in fields:
        column, row = _cell_ref(f.locator)
        if row != binding.row:
            raise ValueError("cell not in recorded position row")
        if f.header_locator is not None:
            ends = f.header_locator.split(":")
            if len(ends) not in (1, 2):
                raise ValueError("invalid merged header reference")
            c1, r1 = _cell_ref(ends[0])
            c2, r2 = _cell_ref(ends[-1])
            if not c1 <= column <= c2 or not r1 <= r2 < row:
                raise ValueError("header locator not attributable to position column")


@dataclass(frozen=True, slots=True)
class PositionProjection:
    binding: RowBinding
    fields: tuple[CellObservation, ...]
    name: str | None
    quantity_decimal: Decimal | None
    unit_normalized: str | None
    unit_price_decimal: Decimal | None
    line_total_decimal: Decimal | None
    currency: str | None
    # Raw as-published code/namespace/version; no classifier crosswalk.
    source_code: tuple[str | None, str | None, str | None]
    unresolved: tuple[str, ...]
    row_extraction_resolved: bool
    qualification: str = "REVIEW"
    equivalence_verified: bool = False


def project_position(
    binding: RowBinding, fields: tuple[CellObservation, ...]
) -> PositionProjection:
    if (
        type(binding) is not RowBinding
        or type(fields) is not tuple
        or not fields
        or not all(type(x) is CellObservation for x in fields)
    ):
        raise ValueError("invalid position observations")
    if len({f.field for f in fields}) != len(fields) or len(
        {f.locator for f in fields}
    ) != len(fields):
        raise ValueError("duplicate position field or source cell")
    _check_cells(binding, fields)
    by_field = {f.field: f for f in fields}

    def literal(kind: Field) -> str | None:
        obs = by_field.get(kind)
        return obs.raw if obs is not None and obs.usable else None

    name = literal(Field.NAME)
    raw_unit = literal(Field.UNIT)
    unit = (
        _UNITS.get(raw_unit.strip().casefold().replace(" ", ""))
        if raw_unit is not None
        else None
    )
    raw_cur = literal(Field.CURRENCY)
    currency = _CURRENCIES.get(raw_cur.strip()) if raw_cur is not None else None
    qty = _number(by_field.get(Field.QUANTITY), positive=True)
    unit_price = _number(by_field.get(Field.UNIT_PRICE), positive=False)
    total = _number(by_field.get(Field.LINE_TOTAL), positive=False)
    code = tuple(
        literal(x) for x in (Field.CODE, Field.CODE_NAMESPACE, Field.CODE_VERSION)
    )
    reasons = [
        f"{f.field.value}:{f.state.value}"
        for f in fields
        if not f.usable and f.state is not ValueState.NOT_PUBLISHED
    ]
    for field, value in (
        (Field.NAME, name),
        (Field.QUANTITY, qty),
        (Field.UNIT, unit),
        (Field.UNIT_PRICE, unit_price),
        (Field.LINE_TOTAL, total),
        (Field.CURRENCY, currency),
    ):
        if value is None:
            reasons.append(f"{field.value}:UNKNOWN")
    if (unit_price is not None and unit_price == 0) or (
        total is not None and total == 0
    ):
        reasons.append("PRICE_ZERO_AS_PUBLISHED_REVIEW")
    if any(x is not None for x in code) and any(x is None for x in code):
        reasons.append("CODE_NAMESPACE_OR_VERSION_UNKNOWN")
    if literal(Field.ANALOG_TERMS) is not None:
        reasons.append("ANALOG_TERMS_REQUIRE_DOCUMENT_REVIEW")
    row_resolved = name is not None and all(
        f.usable or f.state is ValueState.NOT_PUBLISHED for f in fields
    )
    return PositionProjection(
        binding,
        fields,
        name,
        qty,
        unit,
        unit_price,
        total,
        currency,
        code,
        tuple(reasons),
        row_resolved,
    )


class RowStatus(StrEnum):
    POSITION = "POSITION"
    NOT_POSITION = "NOT_POSITION"
    REVIEW = "REVIEW"
    UNREADABLE = "UNREADABLE"


class PartStatus(StrEnum):
    EXTRACTED = "EXTRACTED"
    REVIEW = "REVIEW"
    UNREADABLE = "UNREADABLE"
    UNSUPPORTED = "UNSUPPORTED"
    ENCRYPTED = "ENCRYPTED"
    OVERLIMIT = "OVERLIMIT"
    FAILED = "FAILED"


@dataclass(frozen=True, slots=True)
class ExpectedPartRows:
    part_sha256: str
    part_binding_sha256: str
    denominator_evidence_sha256: str
    row_ordinals: tuple[int, ...] | None

    def __post_init__(self):
        _pin(self.part_sha256)
        _pin(self.part_binding_sha256)
        _pin(self.denominator_evidence_sha256)
        if self.row_ordinals is not None:
            if (
                type(self.row_ordinals) is not tuple
                or len(self.row_ordinals) > MAX_ROWS
            ):
                raise ValueError("invalid expected row denominator")
            for row in self.row_ordinals:
                _positive(row)
            if len(set(self.row_ordinals)) != len(self.row_ordinals):
                raise ValueError("duplicate expected row")


@dataclass(frozen=True, slots=True)
class RecordedRow:
    ordinal: int
    status: RowStatus
    evidence_sha256: str
    position: PositionProjection | None = None

    def __post_init__(self):
        _positive(self.ordinal)
        _pin(self.evidence_sha256)
        if type(self.status) is not RowStatus:
            raise ValueError("invalid recorded row disposition")
        if self.status is RowStatus.POSITION:
            if (
                type(self.position) is not PositionProjection
                or self.position.binding.row != self.ordinal
            ):
                raise ValueError("position not bound to row")
            if (
                project_position(self.position.binding, self.position.fields)
                != self.position
            ):
                raise ValueError("position projection differs from recorded literals")
        elif self.position is not None:
            raise ValueError("position attached to non-position disposition")


@dataclass(frozen=True, slots=True)
class RecordedPart:
    part_sha256: str
    part_binding_sha256: str
    receipt_sha256: str
    status: PartStatus
    rows: tuple[RecordedRow, ...]

    def __post_init__(self):
        _pin(self.part_sha256)
        _pin(self.part_binding_sha256)
        _pin(self.receipt_sha256)
        if (
            type(self.status) is not PartStatus
            or type(self.rows) is not tuple
            or len(self.rows) > MAX_ROWS
            or not all(type(x) is RecordedRow for x in self.rows)
        ):
            raise ValueError("invalid recorded part")
        if len({r.ordinal for r in self.rows}) != len(self.rows):
            raise ValueError("duplicate recorded row")
        for r in self.rows:
            if r.position is not None and (
                r.position.binding.part_sha256 != self.part_sha256
                or r.position.binding.part_binding_sha256 != self.part_binding_sha256
            ):
                raise ValueError("foreign position part")


@dataclass(frozen=True, slots=True)
class RecordedExtraction:
    expected_parts: int | None
    observed_parts: int
    expected_rows: int | None
    observed_rows: int
    unresolved_parts: int
    unresolved_rows: int
    structurally_complete: bool
    truncated: bool
    # The shared inventory/extraction adapter must authenticate evidence.
    actual_extraction_verified: bool = False


def assess_recorded_extraction(
    expected: tuple[ExpectedPartRows, ...] | None,
    observed: tuple[RecordedPart, ...],
    *,
    truncated: bool,
) -> RecordedExtraction:
    """Reconcile the declared denominator; never authenticate proof or contents."""
    if (
        type(truncated) is not bool
        or type(observed) is not tuple
        or len(observed) > MAX_PARTS
        or not all(type(x) is RecordedPart for x in observed)
    ):
        raise ValueError("invalid extraction record")
    # Identical source bytes can belong to different pages or sheets.
    by_part = {x.part_binding_sha256: x for x in observed}
    if len(by_part) != len(observed):
        raise ValueError("duplicate recorded part")
    observed_rows = sum(len(x.rows) for x in observed)
    if observed_rows > MAX_ROWS:
        raise ValueError("observed rows over bound")
    if expected is None:
        return RecordedExtraction(
            None,
            len(observed),
            None,
            observed_rows,
            len(observed),
            observed_rows,
            False,
            truncated,
        )
    if (
        type(expected) is not tuple
        or len(expected) > MAX_PARTS
        or not all(type(x) is ExpectedPartRows for x in expected)
    ):
        raise ValueError("invalid expected parts")
    expected_by_part = {x.part_binding_sha256: x for x in expected}
    if len(expected_by_part) != len(expected) or set(by_part) - set(expected_by_part):
        raise ValueError("duplicate or foreign recorded part")
    declared_total = sum(
        len(x.row_ordinals) for x in expected if x.row_ordinals is not None
    )
    if declared_total > MAX_ROWS:
        raise ValueError("expected rows over bound")
    total = (
        declared_total if all(x.row_ordinals is not None for x in expected) else None
    )
    unresolved_parts = 0
    unresolved_rows = 0
    for item in expected:
        part = by_part.get(item.part_binding_sha256)
        if part is not None and part.part_sha256 != item.part_sha256:
            raise ValueError("foreign part artifact digest")
        if item.row_ordinals is None:
            unresolved_parts += 1
            unresolved_rows += len(part.rows) if part else 0
            continue
        declared = set(item.row_ordinals)
        if part is None:
            unresolved_parts += 1
            unresolved_rows += len(declared)
            continue
        records = {r.ordinal: r for r in part.rows}
        if set(records) - declared:
            raise ValueError("foreign recorded row")
        missing = len(declared - set(records))
        unresolved = sum(
            r.status in (RowStatus.REVIEW, RowStatus.UNREADABLE)
            or (
                r.status is RowStatus.POSITION
                and not r.position.row_extraction_resolved
            )
            for r in part.rows
        )
        unresolved_rows += missing + unresolved
        if part.status is not PartStatus.EXTRACTED or missing or unresolved:
            unresolved_parts += 1
    return RecordedExtraction(
        len(expected),
        len(observed),
        total,
        observed_rows,
        unresolved_parts,
        unresolved_rows,
        bool(expected)
        and total is not None
        and not truncated
        and unresolved_parts == 0
        and unresolved_rows == 0,
        truncated,
    )
