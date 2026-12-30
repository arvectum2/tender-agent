"""Bounded diagnostics on registered documents, not proof of complete source inventory."""
from __future__ import annotations

import re
from collections import Counter

MAX_DOCUMENTS = 512
_SHA256 = re.compile(r"[a-f0-9]{64}", re.ASCII)
_ORIGINAL = {"pending": "original_not_attempted", "failed": "original_failed", "skipped": "original_skipped"}
_EXTRACTION = {"pending": "extraction_not_attempted", "failed": "extraction_failed", "unsupported": "format_unsupported"}


def processing_gap(metadata: dict | None) -> str | None:
    """Read explicit source extraction limitations, including old DP receipts."""
    if metadata is None:
        return None
    if not isinstance(metadata, dict):
        return "processing_metadata_invalid"
    ocr = metadata.get("ocr")
    truncated = metadata.get("text_truncated")
    if truncated is True:
        return "extraction_truncated"
    if truncated is not None and type(truncated) is not bool:
        return "processing_metadata_invalid"
    if ocr is not None and not isinstance(ocr, dict):
        return "processing_metadata_invalid"
    if isinstance(ocr, dict):
        unresolved = ocr.get("unresolved_page_numbers")
        if unresolved is not None:
            if not isinstance(unresolved, (list, tuple)):
                return "processing_metadata_invalid"
            if unresolved:
                return "ocr_pages_unresolved"
    return None


def _status(mapping, value, unknown):
    return mapping.get(value, unknown) if isinstance(value, str) else unknown


def _registered_document_state(doc) -> str:
    stored = getattr(doc, "download_status", None)
    if stored != "downloaded":
        return _status(_ORIGINAL, stored, "original_status_unknown")
    pin = getattr(doc, "sha256", None)
    size = getattr(doc, "size_bytes", None)
    path = getattr(doc, "local_path", None)
    if (not isinstance(pin, str) or not _SHA256.fullmatch(pin)
            or type(size) is not int or size <= 0 or not isinstance(path, str) or not path):
        return "original_receipt_missing"
    extracted = getattr(doc, "text_extraction_status", None)
    if extracted != "extracted":
        return _status(_EXTRACTION, extracted, "extraction_status_unknown")
    path, chars = getattr(doc, "extracted_text_path", None), getattr(doc, "extracted_text_chars", None)
    if not isinstance(path, str) or not path or type(chars) is not int or chars <= 0:
        return "extracted_text_receipt_missing"
    raw = getattr(doc, "raw_meta", None)
    processing = raw.get("data_platform_processing") if isinstance(raw, dict) else None
    if not isinstance(processing, dict) or processing.get("metadata_available") is not True:
        return "processing_receipt_missing"
    metadata = processing.get("metadata")
    if not isinstance(metadata, dict):
        return "processing_receipt_missing"
    if gap := processing_gap(metadata):
        return gap
    if gap := processing_gap(metadata.get("pdf_companion_metadata")):
        return gap
    ocr = processing.get("ocr_review")
    if not isinstance(ocr, dict) or ocr.get("requires_review") is not False:
        return "ocr_or_processing_review_required"
    return "projection_recorded"


def registered_document_coverage(documents) -> dict:
    """Count metadata states only; never re-read bytes or claim semantic completeness.

    Derived archive members and originals remain registered rows. They cannot
    substitute for an independently observed expected source inventory.
    """
    n = len(documents)
    counts = Counter(_registered_document_state(d) for d in documents) if n <= MAX_DOCUMENTS else Counter()
    passed = counts.get("projection_recorded", 0)
    state = (
        "UNASSESSED_LIMIT" if n > MAX_DOCUMENTS else
        "NO_REGISTERED_DOCUMENTS" if n == 0 else
        "REGISTERED_PROJECTIONS_RECORDED" if passed == n else
        "REGISTERED_DOCUMENT_GAPS"
    )
    return {
        "schema": "ta.registered-document-coverage/1",
        "state": state,
        "registered_documents": n,
        "states": dict(sorted(counts.items())),
        "source_inventory_completeness_verified": False,
        "original_bytes_rechecked": False,
        "semantic_extraction_completeness_verified": False,
    }
