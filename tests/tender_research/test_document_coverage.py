"""Diagnostics do not conflate searchable chunks or registered documents with completeness."""
from types import SimpleNamespace

import pytest

from src.tender_research.api import PreparationStatusResponse, _to_prepare_response
from src.tender_research.rag.data_platform import _ocr_review_projection
from src.tender_research.rag.document_coverage import (
    MAX_DOCUMENTS,
    registered_document_coverage,
)
from src.tender_research.rag.job_runner import _prepare_result_payload
from src.tender_research.rag.prepare_service import TenderPreparationResult


def _document(*, metadata=None, review=False, **overrides):
    attrs = {
        "download_status": "downloaded",
        "local_path": "/not/read/or/disclosed",
        "sha256": "a" * 64,
        "size_bytes": 28,
        "text_extraction_status": "extracted",
        "extracted_text_path": "/private/not/returned",
        "extracted_text_chars": 20,
        "raw_meta": {"data_platform_processing": {
            "metadata_available": True, "metadata": metadata or {}, "ocr_review": {"requires_review": review},
        }},
    }
    return SimpleNamespace(**(attrs | overrides))


@pytest.mark.parametrize(("doc", "reason"), [
    (_document(download_status="pending"), "original_not_attempted"),
    (_document(download_status="failed"), "original_failed"),
    (_document(download_status="skipped"), "original_skipped"),
    (_document(sha256=None), "original_receipt_missing"),
    (_document(text_extraction_status="pending"), "extraction_not_attempted"),
    (_document(text_extraction_status="failed"), "extraction_failed"),
    (_document(text_extraction_status="unsupported"), "format_unsupported"),
    (_document(extracted_text_chars=0), "extracted_text_receipt_missing"),
    (_document(raw_meta=None), "processing_receipt_missing"),
    (_document(metadata={"text_truncated": True}), "extraction_truncated"),
    (_document(metadata={"ocr": {"unresolved_page_numbers": [2]}}), "ocr_pages_unresolved"),
    (_document(metadata={"pdf_companion_metadata": {"text_truncated": True}}), "extraction_truncated"),
    (_document(metadata={"ocr": {"unresolved_page_numbers": "invalid"}}), "processing_metadata_invalid"),
    (_document(review=True), "ocr_or_processing_review_required"),
])
def test_one_good_projection_cannot_hide_a_registered_gap(doc, reason):
    result = registered_document_coverage([_document(), doc])
    assert result["state"] == "REGISTERED_DOCUMENT_GAPS"
    assert result["states"] == {"projection_recorded": 1, reason: 1}
    assert result["registered_documents"] == 2
    assert result["source_inventory_completeness_verified"] is False
    assert result["semantic_extraction_completeness_verified"] is False
    assert result["original_bytes_rechecked"] is False
    assert "/private" not in repr(result)


def test_empty_bounded_and_success_without_completeness_claim():
    assert registered_document_coverage([])["state"] == "NO_REGISTERED_DOCUMENTS"
    assert registered_document_coverage([None] * (MAX_DOCUMENTS + 1))["state"] == "UNASSESSED_LIMIT"
    result = registered_document_coverage([_document()])
    assert result["state"] == "REGISTERED_PROJECTIONS_RECORDED"
    assert result["source_inventory_completeness_verified"] is False
    assert result["semantic_extraction_completeness_verified"] is False


@pytest.mark.parametrize("metadata", [
    {"text_truncated": True},
    {"ocr": {"unresolved_page_numbers": [1]}},
    {"ocr": {"provider": "test", "mean_confidence": float("nan")}},
    {"ocr": {"provider": "test", "mean_confidence": 101}},
])
def test_ocr_keeps_explicit_incomplete_evidence_under_review(metadata):
    review = _ocr_review_projection(metadata)
    assert review["requires_review"] is True


def test_existing_prepare_status_and_background_transmit_the_distinction():
    coverage = registered_document_coverage([_document(text_extraction_status="unsupported")])
    result = TenderPreparationResult(ready_for_analysis=True, document_coverage=coverage)
    assert _to_prepare_response(result).document_coverage == coverage
    assert _prepare_result_payload(result)["document_coverage"] == coverage
    response = PreparationStatusResponse(registry_number="synthetic",
                                         ready_for_analysis=True, document_coverage=coverage)
    assert response.ready_for_analysis is True
    assert response.document_coverage["state"] == "REGISTERED_DOCUMENT_GAPS"
