from dataclasses import replace
from decimal import Decimal

import pytest

from scripts.research.position_evidence_projection import (
    CellObservation,
    ExpectedPartRows,
    Field,
    NumberFormat,
    PartStatus,
    RecordedPart,
    RecordedRow,
    RowBinding,
    RowStatus,
    SourceLayout,
    ValueState,
    assess_recorded_extraction,
    project_position,
)


def bind(**changes):
    base = RowBinding(
        "1" * 64,
        "2" * 64,
        "3" * 64,
        "synthetic-doc",
        "4" * 64,
        "5" * 64,
        None,
        SourceLayout.XLSX,
        "Лист 1",
        "6" * 64,
        3,
    )
    return replace(base, **changes)


def cell(field, raw, column, **kw):
    return CellObservation(field, raw, column + "3", **kw)


def name():
    return cell(
        Field.NAME, "Электродвигатель условной модели", "A", header_locator="A1:A2"
    )


def test_literal_merged_header_and_separate_price_currency():
    fields = (
        name(),
        cell(
            Field.QUANTITY,
            "1 234,50",
            "B",
            number_format=NumberFormat.COMMA_DECIMAL,
            header_locator="B1:B2",
        ),
        cell(Field.UNIT, "штука", "C"),
        cell(Field.UNIT_PRICE, "100,25", "D", number_format=NumberFormat.COMMA_DECIMAL),
        cell(
            Field.LINE_TOTAL,
            "123 999,00",
            "E",
            number_format=NumberFormat.COMMA_DECIMAL,
        ),
        cell(Field.CURRENCY, "USD", "F"),
        cell(Field.CODE, "27.11.22", "G"),
        cell(Field.CODE_NAMESPACE, "ОКПД2", "H"),
        cell(Field.ANALOG_TERMS, "или эквивалент", "I"),
    )
    p = project_position(bind(), fields)
    assert p.fields == fields and p.binding.original_sha256 == "4" * 64
    assert p.quantity_decimal == Decimal("1234.50") and p.unit_normalized == "шт"
    assert p.unit_price_decimal == Decimal("100.25")
    assert p.line_total_decimal == Decimal("123999.00")  # published not recomputed
    assert p.currency == "USD"
    assert p.source_code == ("27.11.22", "ОКПД2", None)
    assert p.row_extraction_resolved and not p.equivalence_verified
    assert p.qualification == "REVIEW"
    assert "CODE_NAMESPACE_OR_VERSION_UNKNOWN" in p.unresolved
    assert "ANALOG_TERMS_REQUIRE_DOCUMENT_REVIEW" in p.unresolved


@pytest.mark.parametrize(
    "raw",
    [
        "1,000",
        "до 10",
        "1-2",
        "0",
        "-5",
        "10 шт",
        "1e3",
        "2 00",
        "NaN",
        "Infinity",
        "1.2",
    ],
)
def test_ambiguous_quantity_not_defaulted(raw):
    p = project_position(bind(), (name(), cell(Field.QUANTITY, raw, "B")))
    assert p.quantity_decimal is None
    assert "QUANTITY:UNKNOWN" in p.unresolved
    assert p.currency is None and p.unit_normalized is None


@pytest.mark.parametrize(
    "raw",
    ["12 34,50", "1 234.50", "1 234\u00a0567,50", "1,2,3", "до 100", "5-10", "1e6"],
)
def test_bounded_decimal_grouping(raw):
    p = project_position(
        bind(),
        (
            name(),
            cell(Field.UNIT_PRICE, raw, "B", number_format=NumberFormat.COMMA_DECIMAL),
        ),
    )
    assert p.unit_price_decimal is None


def test_unknown_zero_and_no_computation():
    p = project_position(bind(), (name(), cell(Field.UNIT_PRICE, "0", "B")))
    assert p.unit_price_decimal == 0 and p.line_total_decimal is None
    assert p.quantity_decimal is None and p.currency is None
    assert "PRICE_ZERO_AS_PUBLISHED_REVIEW" in p.unresolved
    p = project_position(
        bind(),
        (name(), cell(Field.QUANTITY, "10", "B"), cell(Field.LINE_TOTAL, "100", "C")),
    )
    assert p.quantity_decimal == 10 and p.line_total_decimal == 100
    assert p.unit_price_decimal is None


def test_formula_preserved_but_never_executed_or_promoted():
    f = cell(Field.QUANTITY, "=SUM(B1:B2)", "B", state=ValueState.FORMULA_UNVERIFIED)
    p = project_position(bind(), (name(), f))
    assert p.fields[1].raw == f.raw
    assert p.quantity_decimal is None and not p.row_extraction_resolved
    with pytest.raises(ValueError):
        cell(Field.QUANTITY, "=10", "B")


@pytest.mark.parametrize(
    "bad",
    [
        Decimal("NaN"),
        Decimal("Infinity"),
        Decimal("-0.1"),
        Decimal("1.01"),
        float("nan"),
        True,
    ],
)
def test_ocr_confidence_declared_range_and_type(bad):
    with pytest.raises(ValueError):
        cell(
            Field.NAME,
            "неразборчиво",
            "A",
            state=ValueState.OCR_UNRESOLVED,
            ocr_confidence=bad,
        )


def test_ocr_unresolved_and_reviewed_have_distinct_provenance():
    f = cell(
        Field.QUANTITY,
        "10",
        "B",
        state=ValueState.OCR_UNRESOLVED,
        ocr_confidence=Decimal("0.99"),
    )
    p = project_position(bind(), (name(), f))
    assert p.quantity_decimal is None and not p.row_extraction_resolved
    with pytest.raises(ValueError):
        replace(f, state=ValueState.OCR_REVIEWED)
    verified = replace(
        f,
        state=ValueState.OCR_REVIEWED,
        ocr_calibration_sha256="a" * 64,
        ocr_review_sha256="b" * 64,
    )
    p = project_position(bind(), (name(), verified))
    assert p.quantity_decimal == 10 and p.row_extraction_resolved


@pytest.mark.parametrize("position", ["A2", "XFE3", "A1048577", "$A$3", "A3:B3"])
def test_cross_row_or_invalid_excel_locator_rejected(position):
    with pytest.raises(ValueError):
        project_position(bind(), (replace(name(), locator=position),))


@pytest.mark.parametrize("header", ["B1:B2", "A3:A4", "A2:A1", "A1:B2:C3"])
def test_foreign_or_reversed_merged_header_rejected(header):
    with pytest.raises(ValueError):
        project_position(bind(), (replace(name(), header_locator=header),))


def test_source_layout_page_and_duplicate_evidence():
    with pytest.raises(ValueError):
        bind(layout=SourceLayout.PDF)
    p = project_position(
        bind(layout=SourceLayout.PDF, page=2),
        (replace(name(), locator="table:2/column:1", header_locator=None),),
    )
    assert p.binding.page == 2
    with pytest.raises(ValueError):
        project_position(bind(), (name(), replace(name(), field=Field.QUANTITY)))
    with pytest.raises(ValueError):
        project_position(bind(), (name(), replace(name(), locator="B3")))


def plan():
    return (
        ExpectedPartRows("6" * 64, bind().part_binding_sha256, "a" * 64, (3, 4)),
        ExpectedPartRows("7" * 64, "9" * 64, "b" * 64, ()),
    )


def parts(position=None):
    p = position or project_position(bind(), (name(),))
    rows = (
        RecordedRow(3, RowStatus.POSITION, "c" * 64, p),
        RecordedRow(4, RowStatus.NOT_POSITION, "d" * 64),
    )
    return (
        RecordedPart(
            "6" * 64, bind().part_binding_sha256, "e" * 64, PartStatus.EXTRACTED, rows
        ),
        RecordedPart("7" * 64, "9" * 64, "f" * 64, PartStatus.EXTRACTED, ()),
    )


def test_complete_structural_not_authenticated_or_documents_complete():
    r = assess_recorded_extraction(plan(), parts(), truncated=False)
    assert r.structurally_complete and not r.actual_extraction_verified
    assert (r.expected_parts, r.observed_parts, r.expected_rows, r.observed_rows) == (
        2,
        2,
        2,
        2,
    )
    assert (r.unresolved_parts, r.unresolved_rows) == (0, 0)
    p = parts()[0].rows[0].position
    assert p.row_extraction_resolved and p.quantity_decimal is None
    # A missing published field is not an unreadable row or qualification.
    assert p.qualification == "REVIEW"


def test_missing_part_empty_expected_rows_still_require_receipt():
    r = assess_recorded_extraction(plan(), parts()[:1], truncated=False)
    assert not r.structurally_complete and r.unresolved_parts == 1


def test_missing_unreadable_or_formula_row_holds():
    a, b = parts()
    r = assess_recorded_extraction(
        plan(), (replace(a, rows=a.rows[:1]), b), truncated=False
    )
    assert not r.structurally_complete and r.unresolved_rows == 1
    unread = RecordedRow(3, RowStatus.UNREADABLE, "c" * 64)
    r = assess_recorded_extraction(
        plan(), (replace(a, rows=(unread, a.rows[1])), b), truncated=False
    )
    assert not r.structurally_complete and r.unresolved_rows == 1
    formula = project_position(
        bind(),
        (name(), cell(Field.QUANTITY, "=10", "B", state=ValueState.FORMULA_UNVERIFIED)),
    )
    r = assess_recorded_extraction(plan(), parts(formula), truncated=False)
    assert not r.structurally_complete and r.unresolved_rows == 1


@pytest.mark.parametrize(
    "state",
    [
        PartStatus.REVIEW,
        PartStatus.ENCRYPTED,
        PartStatus.UNSUPPORTED,
        PartStatus.OVERLIMIT,
        PartStatus.FAILED,
    ],
)
def test_terminal_nonextracted_part_never_complete(state):
    a, b = parts()
    r = assess_recorded_extraction(
        plan(), (a, replace(b, status=state)), truncated=False
    )
    assert not r.structurally_complete and r.unresolved_parts == 1


def test_unknown_denominator_or_truncation_never_complete():
    r = assess_recorded_extraction(None, parts(), truncated=False)
    assert not r.structurally_complete and r.expected_rows is None
    a, b = plan()
    r = assess_recorded_extraction(
        (replace(a, row_ordinals=None), b), parts(), truncated=False
    )
    assert not r.structurally_complete and r.expected_rows is None
    r = assess_recorded_extraction(plan(), parts(), truncated=True)
    assert not r.structurally_complete and r.truncated


def test_no_foreign_duplicate_row_or_rewritten_projection():
    a, b = parts()
    with pytest.raises(ValueError):
        replace(a, rows=(a.rows[0], a.rows[0]))
    with pytest.raises(ValueError):
        assess_recorded_extraction(plan(), (a, a), truncated=False)
    with pytest.raises(ValueError):
        assess_recorded_extraction(
            plan(), (a, replace(b, part_sha256="8" * 64)), truncated=False
        )
    with pytest.raises(ValueError):
        assess_recorded_extraction(
            plan(),
            (replace(a, rows=(a.rows[0], replace(a.rows[1], ordinal=5))), b),
            truncated=False,
        )
    with pytest.raises(ValueError):
        replace(a, part_sha256="8" * 64)
    with pytest.raises(ValueError):
        replace(
            a.rows[0],
            position=replace(a.rows[0].position, quantity_decimal=Decimal(100)),
        )


def test_foreign_revision_even_with_same_part_artifact_rejected():
    foreign = project_position(bind(notice_revision_sha256="8" * 64), (name(),))
    with pytest.raises(ValueError):
        parts(foreign)
    a, b = parts()
    with pytest.raises(ValueError):
        assess_recorded_extraction(
            plan(), (a, replace(b, part_binding_sha256="8" * 64)), truncated=False
        )


def test_byte_identical_distinct_part_identity_is_not_duplicate():
    second_binding = bind(part_id="Лист 2")
    p1 = project_position(bind(), (name(),))
    p2 = project_position(second_binding, (name(),))
    assert p1.binding.part_sha256 == p2.binding.part_sha256
    assert p1.binding.part_binding_sha256 != p2.binding.part_binding_sha256
    expected = tuple(
        ExpectedPartRows(
            p.binding.part_sha256, p.binding.part_binding_sha256, "a" * 64, (3,)
        )
        for p in (p1, p2)
    )
    observed = tuple(
        RecordedPart(
            p.binding.part_sha256,
            p.binding.part_binding_sha256,
            "b" * 64,
            PartStatus.EXTRACTED,
            (RecordedRow(3, RowStatus.POSITION, "c" * 64, p),),
        )
        for p in (p1, p2)
    )
    r = assess_recorded_extraction(expected, observed, truncated=False)
    assert r.structurally_complete and r.expected_parts == 2 and r.expected_rows == 2
