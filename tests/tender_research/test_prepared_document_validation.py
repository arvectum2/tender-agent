import json
from dataclasses import replace
from datetime import UTC, datetime, timedelta

import pytest

from src.tender_research.prepared_document_validation import (
    HeldPreparedExtraction,
    HeldPrivateReceipt,
    validate_prepared_document,
)
from src.tender_research.providers import ri223_rar_capture as capture
from src.tender_research.providers import ri223_rar_members as rar
from tests.soap_discovery.test_archive_document_inventory import ref223, sha
from tests.tender_research.test_edition_capture import candidate, package
from tests.tender_research.test_ri223_rar_capture import observe, prepare

NOW = datetime(2026, 12, 30, 10, tzinfo=UTC)
NOTICE_RAR = ref223().replace(b"spec.zip", b"spec.rar")


def receipt(body):
    raw = json.dumps(body, ensure_ascii=False).encode()
    return HeldPrivateReceipt(raw, sha(raw))


def source44():
    item = candidate()
    item.observe_verified_direct(
        final_url=item.request_url,
        content=package(),
        observed_at=NOW - timedelta(minutes=30),
    )
    return item.result


def source223(monkeypatch, *, failure=False):
    item = prepare()

    def extract(path):
        if failure:
            raise rar.Ri223RarError("fixture")
        return (
            rar.Ri223RarMember("spec.pdf", "spec.pdf", b"%PDF-fixture"),
            rar.Ri223RarMember("scope.docx", "scope.docx", b"office-fixture"),
        )

    monkeypatch.setattr(capture, "extract_ri223_rar_members", extract)
    observe(item, observed_at=NOW - timedelta(minutes=30), trusted_now=NOW)
    monkeypatch.setattr(
        capture,
        "extract_ri223_rar_members",
        lambda *_: pytest.fail("validation must not repeat extraction"),
    )
    return item


def validate(source, **changes):
    if type(source) is capture.PreparedRarCapture:
        kwargs = {
            "expected_original_receipt_sha256": source.result.receipt_sha256,
            "ri223_notice_bytes": NOTICE_RAR,
        }
    else:
        kwargs = {"expected_original_receipt_sha256": source.held_receipt_sha256}
    kwargs.update(trusted_now=NOW)
    kwargs.update(changes)
    return validate_prepared_document(source, **kwargs)


def current(report, **changes):
    body = {
        k: report[k]
        for k in ("law", "registry", "edition", "source_kind", "source_sha256")
    }
    body.update(
        schema="ta.current-edition-admission/1",
        scope="CURRENT_EDITION_ADMITTED",
        observed_at=NOW.isoformat(),
    )
    body.update(changes)
    return receipt(body)


def extraction(report, index=0, text=b"synthetic extracted text", **changes):
    unit = report["units"][index]
    body = {
        "schema": "ta.prepared-local-extraction/1",
        "source_receipt_sha256": report["original_receipt_sha256"],
        "document_key": unit["document_key"],
        "content_sha256": unit["content_sha256"],
        "status": "extracted",
        "text_sha256": sha(text),
        "text_chars": len(text.decode()),
        "processing_metadata": {"text_truncated": False},
        "observed_at": NOW.isoformat(),
    }
    body.update(changes)
    return HeldPreparedExtraction(receipt(body), text)


def test_44_exact_receipt_with_current_pin_and_explicit_projection():
    source = source44()
    first = validate(source)
    assert first["law"] == "44fz" and first["edition"] == 2
    assert first["current_edition_state"] == "CURRENT_EDITION_NOT_ADMITTED"
    assert first["units"][0]["extraction_state"] == "EXTRACTION_NOT_ATTEMPTED"
    out = validate(
        source, current_edition=current(first), extractions=(extraction(first),)
    )
    assert out["current_edition_state"] == "MATCHES_SUPPLIED_CURRENT_EDITION_PIN"
    assert out["units"][0]["extraction_state"] == "EXACT_TEXT_PROJECTION_RECORDED"
    assert not any(
        out[k]
        for k in (
            "current_live_verified",
            "registration_authorized",
            "index_authorized",
            "semantic_completeness_verified",
            "source_inventory_completeness_verified",
        )
    )
    assert "synthetic extracted text" not in json.dumps(out)


def test_current_pin_mismatch_or_staleness_never_promotes_source():
    source = source44()
    first = validate(source)
    assert (
        validate(source, current_edition=current(first, edition=3))[
            "current_edition_state"
        ]
        == "CURRENT_EDITION_PIN_DIFFERENT"
    )
    assert (
        validate(
            source,
            current_edition=current(
                first, observed_at=(NOW - timedelta(hours=2)).isoformat()
            ),
        )["current_edition_state"]
        == "CURRENT_EDITION_PIN_STALE"
    )
    with pytest.raises(ValueError):
        validate(source, current_edition=current(first, registry="0" * 19))
    with pytest.raises(ValueError):
        validate(
            source,
            current_edition=current(
                first, observed_at=(NOW + timedelta(seconds=1)).isoformat()
            ),
        )


def test_223_rebinds_exact_notice_and_members_without_repeat_extraction(monkeypatch):
    source = source223(monkeypatch)
    first = validate(source)
    assert first["member_state"] == "ALL_SUPPORTED_MEMBERS_STREAMED"
    assert len(first["units"]) == 2
    out = validate(source, extractions=(extraction(first, 0), extraction(first, 1)))
    assert [row["extraction_state"] for row in out["units"]] == [
        "PDF_OCR_COVERAGE_UNCONFIRMED",
        "EXACT_TEXT_PROJECTION_RECORDED",
    ]
    assert not out["semantic_completeness_verified"]
    with pytest.raises(ValueError):
        validate(
            source, ri223_notice_bytes=NOTICE_RAR.replace(b"spec.rar", b"altered.rar")
        )
    with pytest.raises(ValueError):
        validate(source, expected_original_receipt_sha256="f" * 64)
    object.__setattr__(source, "result", replace(source.result, original=b"changed"))
    with pytest.raises(ValueError):
        validate(source)


def test_223_unsafe_archive_no_projectable_children(monkeypatch):
    source = source223(monkeypatch, failure=True)
    first = validate(source)
    assert first["member_state"] == "NEEDS_REVIEW" and first["units"] == []
    assert not first["index_authorized"]


@pytest.mark.parametrize(
    "meta,expected",
    [
        (None, "PROCESSING_COVERAGE_UNCONFIRMED"),
        ({"text_truncated": True}, "EXTRACTION_TRUNCATED"),
        (
            {"text_truncated": False, "ocr": {"unresolved_page_numbers": [2]}},
            "OCR_PAGES_UNRESOLVED",
        ),
        (
            {
                "text_truncated": False,
                "ocr": {"provider": "fixture", "mean_confidence": 50},
            },
            "OCR_OR_PROCESSING_REVIEW_REQUIRED",
        ),
    ],
)
def test_44_incomplete_projection_remains_visible(meta, expected):
    source = source44()
    first = validate(source)
    result = validate(
        source, extractions=(extraction(first, processing_metadata=meta),)
    )
    assert result["units"][0]["extraction_state"] == expected
    assert not result["index_authorized"]


@pytest.mark.parametrize(
    "status,expected",
    [
        ("failed", "EXTRACTION_FAILED"),
        ("empty", "EXTRACTION_EMPTY"),
        ("unsupported", "FORMAT_UNSUPPORTED"),
    ],
)
def test_extraction_outcome_not_conflated_with_unattempted(status, expected):
    source = source44()
    first = validate(source)
    out = validate(source, extractions=(extraction(first, text=b"", status=status),))
    assert out["units"][0]["extraction_state"] == expected


def test_bad_extraction_pin_identity_text_or_chronology_rejected():
    source = source44()
    first = validate(source)
    good = extraction(first)
    for bad in (
        replace(good, text=b"changed"),
        extraction(first, content_sha256="b" * 64),
        extraction(first, source_receipt_sha256="b" * 64),
        extraction(first, observed_at=(NOW - timedelta(hours=1)).isoformat()),
        extraction(first, text_chars=True),
        replace(good, receipt=replace(good.receipt, expected_sha256="d" * 64)),
    ):
        with pytest.raises(ValueError):
            validate(source, extractions=(bad,))
    with pytest.raises(ValueError):
        validate(source, extractions=(good, good))


def test_member_hash_and_strict_member_size_rechecked(monkeypatch):
    source = source223(monkeypatch)
    original = source.result
    altered = replace(original.members[0], content=b"changed")
    object.__setattr__(
        source, "result", replace(original, members=(altered,) + original.members[1:])
    )
    with pytest.raises(ValueError, match="member receipt"):
        validate(source)


def test_pdf_recorded_only_with_explicit_ocr_coverage_and_original_binding(monkeypatch):
    source = source223(monkeypatch)
    first = validate(source)
    metadata = {
        "text_truncated": False,
        "ocr": {
            "page_numbers": [1],
            "unresolved_page_numbers": [],
            "provider": "fixture",
            "mean_confidence": 99,
        },
    }
    out = validate(
        source, extractions=(extraction(first, processing_metadata=metadata),)
    )
    assert out["units"][0]["extraction_state"] == "EXACT_TEXT_PROJECTION_RECORDED"
    assert out["units"][1]["extraction_state"] == "EXTRACTION_NOT_ATTEMPTED"
    metadata["ocr"]["page_numbers"] = ["invalid"]
    out = validate(
        source, extractions=(extraction(first, processing_metadata=metadata),)
    )
    assert out["units"][0]["extraction_state"] == "PROCESSING_METADATA_INVALID"
    assert out["source_inventory_completeness_verified"] is False
