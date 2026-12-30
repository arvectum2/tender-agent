"""Read-only private evidence normalization for prepared 44/RI223 originals.

Caller holds independently admitted receipt pins. No provider, Data
Platform, DB, persistence or external API operation is available.
Current-edition match is not a live source assertion or analysis gate.
"""

from __future__ import annotations

import json
import unicodedata
from dataclasses import dataclass, field
from datetime import datetime, timedelta
from pathlib import PurePosixPath

from src.modules.daily_tender_run.document_recovery import validate_docx
from src.tender_research.edition_links import HeldEditionReceipt, qualify_reuse, sha
from src.tender_research.providers.ri223_rar_capture import (
    RAR_SIGNATURES,
    PreparedRarCapture,
    RarObservation,
    prepare_rar_capture,
)
from src.tender_research.providers.ri223_rar_members import (
    ALLOWED_MEMBER_EXTENSIONS,
    MAX_ENTRIES,
    MAX_EXPANSION_RATIO,
    MAX_MEMBER_BYTES,
    MAX_TOTAL_BYTES,
    Ri223RarMember,
    _safe_member_path,
)
from src.tender_research.rag.data_platform import _ocr_review_projection
from src.tender_research.rag.document_coverage import processing_gap

MAX_METADATA = 256_000
MAX_TEXT = 8_000_000
MAX_TOTAL_TEXT = 64_000_000
CURRENT_PIN_MAX_AGE = timedelta(hours=1)


@dataclass(frozen=True, slots=True)
class HeldPrivateReceipt:
    raw: bytes = field(repr=False)
    expected_sha256: str


@dataclass(frozen=True, slots=True)
class HeldPreparedExtraction:
    receipt: HeldPrivateReceipt
    text: bytes = field(repr=False)


def _unique(pairs):
    result = {}
    for key, value in pairs:
        if key in result:
            raise ValueError("duplicate private receipt key")
        result[key] = value
    return result


def _bad_constant(_):
    raise ValueError("invalid receipt numeric token")


def _body(receipt, *, keys, schema):
    if (
        type(receipt) is not HeldPrivateReceipt
        or type(receipt.raw) is not bytes
        or not 0 < len(receipt.raw) <= MAX_METADATA
        or sha(receipt.raw) != receipt.expected_sha256
    ):
        raise ValueError("private receipt pin mismatch")
    try:
        body = json.loads(
            receipt.raw.decode("utf-8", "strict"),
            object_pairs_hook=_unique,
            parse_constant=_bad_constant,
        )
    except (ValueError, RecursionError) as exc:
        raise ValueError("private receipt malformed") from exc
    if type(body) is not dict or set(body) != keys or body["schema"] != schema:
        raise ValueError("private receipt schema mismatch")
    return body


def _instant(value):
    if type(value) is not str or len(value) > 64:
        raise ValueError("receipt instant invalid")
    result = datetime.fromisoformat(value)
    if result.utcoffset() is None:
        raise ValueError("receipt instant ambiguous")
    return result


def _unit(key, content, filename):
    return {
        "document_key": key,
        "content_sha256": sha(content),
        "bytes": len(content),
        "extension": PurePosixPath(filename).suffix.lower(),
    }


def _source44(source, expected, now):
    if source.held_receipt_sha256 != expected:
        raise ValueError("44 source receipt not independently pinned")
    row = qualify_reuse(
        evidence=source,
        tender_id="unpersisted",
        maximum_original_bytes=MAX_TEXT,
        cutoff=now,
    )
    binary = source.attachment_bytes
    attachment = row["observation"]["attachment"]
    if PurePosixPath(attachment["name"]).suffix.lower() != ".docx":
        raise ValueError("44 prepared original format unreviewed")
    validate_docx(binary)
    return {
        "law": "44fz",
        "registry": source.registry,
        "edition": row["observation"]["edition"]["revision"],
        "source_kind": "PUBLIC_44_DOCUMENTS_PAGE",
        "source_sha256": row["source_page_sha256"],
        "original_sha256": row["original_sha256"],
        "original_bytes": len(binary),
        "original_receipt_sha256": expected,
        "observed_at": row["observed_at"].isoformat(),
        "member_state": "SINGLE_ORIGINAL",
        "units": [_unit(row["attachment_key"], binary, attachment["name"])],
    }


def _source223(source, expected, now, notice_bytes):
    prepared = prepare_rar_capture(
        notice_bytes,
        registry=source.registry,
        edition=source.edition,
        notice_sha256=source.notice_sha256,
        source_archive_sha256=source.source_archive_sha256,
        source_chain_sha256=source.source_chain_sha256,
        source_observed_at=source.source_observed_at,
        source_id=source.source_id,
        maximum_bytes=source.maximum_bytes,
        enabled=True,
    )
    if prepared != source:
        raise ValueError("RI223 prepared source does not match exact held notice")

    observation = source.result
    if (
        type(observation) is not RarObservation
        or observation.receipt_sha256 != expected
    ):
        raise ValueError("RI223 source receipt not independently pinned")
    keys = {
        "schema",
        "registry",
        "edition",
        "notice_sha256",
        "source_archive_sha256",
        "source_chain_sha256",
        "source_observed_at",
        "published_utc",
        "plan_sha256",
        "source_id",
        "filename",
        "url_sha256",
        "status",
        "observed_at",
        "direct_no_redirect",
        "original_sha256",
        "original_bytes",
        "member_status",
        "members",
        "current_live_verified",
        "full_extraction_verified",
        "index_authorized",
        "registration_authorized",
    }
    receipt = _body(
        HeldPrivateReceipt(observation.receipt, expected),
        keys=keys,
        schema="ta.ri223-rar-observation/1",
    )
    exact = {
        "registry": source.registry,
        "edition": source.edition,
        "notice_sha256": source.notice_sha256,
        "source_archive_sha256": source.source_archive_sha256,
        "source_chain_sha256": source.source_chain_sha256,
        "source_observed_at": source.source_observed_at.isoformat(),
        "published_utc": source.published_utc.isoformat()
        if source.published_utc
        else None,
        "plan_sha256": source.plan_sha256,
        "source_id": source.source_id,
        "filename": source.filename,
        "url_sha256": sha(source.request_url.encode()),
    }
    binary = observation.original
    at = _instant(receipt["observed_at"])
    if (
        any(
            receipt[k] != v or type(receipt[k]) is not type(v) for k, v in exact.items()
        )
        or type(receipt["status"]) is not int
        or receipt["status"] != 200
        or receipt["direct_no_redirect"] is not True
        or any(
            receipt[k] is not False
            for k in (
                "current_live_verified",
                "full_extraction_verified",
                "index_authorized",
                "registration_authorized",
            )
        )
        or type(binary) is not bytes
        or not 0 < len(binary) <= source.maximum_bytes <= MAX_TEXT
        or not binary.startswith(RAR_SIGNATURES)
        or len(binary) <= max(map(len, RAR_SIGNATURES))
        or receipt["original_sha256"] != sha(binary)
        or type(receipt["original_bytes"]) is not int
        or receipt["original_bytes"] != len(binary)
        or not source.source_observed_at <= at <= now
        or (source.published_utc is not None and at < source.published_utc)
        or type(observation.members) is not tuple
        or len(observation.members) > MAX_ENTRIES
    ):
        raise ValueError("RI223 original receipt mismatch")
    units, rows, seen = [], [], set()
    for member in observation.members:
        if (
            type(member) is not Ri223RarMember
            or type(member.path) is not str
            or type(member.filename) is not str
            or member.filename != _safe_member_path(member.path).name
            or PurePosixPath(member.filename).suffix.lower()
            not in ALLOWED_MEMBER_EXTENSIONS
            or type(member.content) is not bytes
            or not 0 < len(member.content) <= MAX_MEMBER_BYTES
        ):
            raise ValueError("RI223 unsafe member evidence")
        key = unicodedata.normalize("NFC", member.path).casefold()
        if key in seen:
            raise ValueError("RI223 duplicate member evidence")
        seen.add(key)
        unit = _unit(sha(member.path.encode()), member.content, member.filename)
        units.append(unit)
        rows.append(
            {
                "path_sha256": unit["document_key"],
                "content_sha256": unit["content_sha256"],
                "size_bytes": unit["bytes"],
            }
        )
    total = sum(unit["bytes"] for unit in units)
    member_state = receipt["member_status"]
    if (
        total > MAX_TOTAL_BYTES
        or total > len(binary) * MAX_EXPANSION_RATIO
        or type(receipt["members"]) is not list
        or any(
            type(row) is not dict or type(row.get("size_bytes")) is not int
            for row in receipt["members"]
        )
        or receipt["members"] != rows
        or not (
            (member_state == "NEEDS_REVIEW" and not units)
            or (member_state == "ALL_SUPPORTED_MEMBERS_STREAMED" and units)
        )
    ):
        raise ValueError("RI223 member receipt mismatch")
    return {
        "law": "223fz",
        "registry": source.registry,
        "edition": source.edition,
        "source_kind": "RI223_PURCHASE_NOTICE_XML",
        "source_sha256": source.notice_sha256,
        "original_sha256": sha(binary),
        "original_bytes": len(binary),
        "original_receipt_sha256": expected,
        "observed_at": at.isoformat(),
        "member_state": member_state,
        "units": units,
    }


def _current_state(source, current, now):
    if current is None:
        return "CURRENT_EDITION_NOT_ADMITTED"
    keys = {
        "schema",
        "law",
        "registry",
        "edition",
        "source_kind",
        "source_sha256",
        "observed_at",
        "scope",
    }
    body = _body(current, keys=keys, schema="ta.current-edition-admission/1")
    if (
        body["scope"] != "CURRENT_EDITION_ADMITTED"
        or body["law"] != source["law"]
        or body["registry"] != source["registry"]
        or type(body["edition"]) is not int
        or body["edition"] <= 0
        or body["source_kind"] != source["source_kind"]
        or type(body["source_sha256"]) is not str
        or len(body["source_sha256"]) != 64
        or any(c not in "0123456789abcdef" for c in body["source_sha256"])
    ):
        raise ValueError("current edition scope mismatch")
    at = _instant(body["observed_at"])
    if at > now:
        raise ValueError("current edition receipt from future")
    if now - at > CURRENT_PIN_MAX_AGE:
        return "CURRENT_EDITION_PIN_STALE"
    if any(body[k] != source[k] for k in ("edition", "source_sha256")):
        return "CURRENT_EDITION_PIN_DIFFERENT"
    return "MATCHES_SUPPLIED_CURRENT_EDITION_PIN"


EXTRACTION_KEYS = {
    "schema",
    "source_receipt_sha256",
    "document_key",
    "content_sha256",
    "status",
    "text_sha256",
    "text_chars",
    "processing_metadata",
    "observed_at",
}


def _extraction_state(evidence, body, unit, source, now):
    binary = evidence.text
    at = _instant(body["observed_at"])
    if (
        body["source_receipt_sha256"] != source["original_receipt_sha256"]
        or body["document_key"] != unit["document_key"]
        or body["content_sha256"] != unit["content_sha256"]
        or not _instant(source["observed_at"]) <= at <= now
        or type(binary) is not bytes
        or len(binary) > MAX_TEXT
        or body["text_sha256"] != sha(binary)
        or type(body["text_chars"]) is not int
        or body["text_chars"] != len(binary.decode("utf-8", "strict"))
    ):
        raise ValueError("extraction source, bytes or chronology mismatch")
    status = body["status"]
    if type(status) is not str:
        raise ValueError("invalid extraction status")
    if status in {"failed", "unsupported", "empty"}:
        if binary:
            raise ValueError("nonextracted receipt has text")
        return {
            "failed": "EXTRACTION_FAILED",
            "unsupported": "FORMAT_UNSUPPORTED",
            "empty": "EXTRACTION_EMPTY",
        }[status]
    if status != "extracted" or not binary.decode("utf-8").strip():
        raise ValueError("extraction status or text mismatch")
    metadata = body["processing_metadata"]
    if gap := processing_gap(metadata):
        return gap.upper()
    if type(metadata) is not dict or metadata.get("text_truncated") is not False:
        return "PROCESSING_COVERAGE_UNCONFIRMED"
    ocr = metadata.get("ocr")
    if isinstance(ocr, dict):
        pages = ocr.get("page_numbers")
        if pages is not None and (
            type(pages) is not list
            or any(type(page) is not int or page <= 0 for page in pages)
            or len(set(pages)) != len(pages)
        ):
            return "PROCESSING_METADATA_INVALID"
        provider = ocr.get("provider")
        if provider is not None and (type(provider) is not str or not provider.strip()):
            return "PROCESSING_METADATA_INVALID"
    if unit["extension"] == ".pdf" and (
        type(ocr) is not dict
        or type(ocr.get("page_numbers")) is not list
        or type(ocr.get("unresolved_page_numbers")) is not list
        or ocr["unresolved_page_numbers"]
    ):
        return "PDF_OCR_COVERAGE_UNCONFIRMED"
    if _ocr_review_projection(metadata)["requires_review"] or processing_gap(
        metadata.get("pdf_companion_metadata")
    ):
        return "OCR_OR_PROCESSING_REVIEW_REQUIRED"
    return "EXACT_TEXT_PROJECTION_RECORDED"


def validate_prepared_document(
    source,
    *,
    expected_original_receipt_sha256,
    trusted_now,
    current_edition=None,
    extractions=(),
    ri223_notice_bytes=None,
):
    """Unify private validation only; never authorize source or domain writes."""
    if (
        type(trusted_now) is not datetime
        or trusted_now.utcoffset() is None
        or type(extractions) is not tuple
        or len(extractions) > MAX_ENTRIES
        or any(
            type(e) is not HeldPreparedExtraction or type(e.text) is not bytes
            for e in extractions
        )
        or sum(len(e.text) for e in extractions) > MAX_TOTAL_TEXT
    ):
        raise ValueError("invalid preparation validation scope")
    if type(source) is HeldEditionReceipt:
        if ri223_notice_bytes is not None:
            raise ValueError("unexpected RI223 notice in 44 scope")
        body = _source44(source, expected_original_receipt_sha256, trusted_now)
    elif type(source) is PreparedRarCapture:
        body = _source223(
            source, expected_original_receipt_sha256, trusted_now, ri223_notice_bytes
        )
    else:
        raise ValueError("unsupported prepared source type")
    current = _current_state(body, current_edition, trusted_now)
    units = {row["document_key"]: row for row in body["units"]}
    for unit in units.values():
        unit["extraction_state"] = "EXTRACTION_NOT_ATTEMPTED"
    seen = set()
    for evidence in extractions:
        if type(evidence) is not HeldPreparedExtraction:
            raise ValueError("held extraction required")
        held = _body(
            evidence.receipt,
            schema="ta.prepared-local-extraction/1",
            keys=EXTRACTION_KEYS,
        )
        key = held["document_key"]
        if type(key) is not str or key in seen or key not in units:
            raise ValueError("unknown or duplicate extraction unit")
        seen.add(key)
        units[key]["extraction_state"] = _extraction_state(
            evidence, held, units[key], body, trusted_now
        )
        units[key]["extraction_receipt_sha256"] = evidence.receipt.expected_sha256
    return {
        "schema": "ta.prepared-document-validation/1",
        **body,
        "current_edition_state": current,
        "current_edition_receipt_sha256": current_edition.expected_sha256
        if current_edition
        else None,
        "current_live_verified": False,
        "semantic_completeness_verified": False,
        "source_inventory_completeness_verified": False,
        "registration_authorized": False,
        "index_authorized": False,
    }
