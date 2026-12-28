import hashlib
import json
from datetime import UTC, datetime
from pathlib import Path

from src.modules.owner_manual_register.chat_schemas import (
    MarketCandidatesRequest,
    SourceDocumentsRequest,
)
from src.modules.owner_manual_register.chat_service import (
    ChatTenderService,
    OwnerBinding,
    VerifiedTransportPrincipal,
)
from src.modules.owner_manual_register.chat_source import (
    HeldCaseDocuments,
    HeldCasePins,
    market_candidates,
)

NOW = datetime(2026, 12, 28, 10, tzinfo=UTC)
SHA = "a" * 64
CAT = Path("specs/015-granular-procurement-card/field-catalog.v1.json").read_bytes()


def snapshot():
    return {
        "projection": {
            "source": "VERIFIED_EIS_ARCHIVE_SOURCE",
            "current_market_complete": False,
            "eligibility_verified": False,
            "live_status_verified": False,
            "cancellation_scope_verified": False,
            "observed_at_utc": "2026-12-28T09:30:00Z",
            "source_report_sha256": "b" * 64,
            "source_shortlist_sha256": "c" * 64,
            "source_cells": [],
            "profile_coverage": {},
            "rows": [
                {
                    "law": "44fz",
                    "profile": "arvectum-it",
                    "state": "OBSERVED_CANDIDATE",
                    "deadline_utc": "2027-01-11T10:00:00Z",
                    "title": "Public fixture",
                    "buyer": "Buyer",
                    "registry_number": "12345",
                    "price_rub": "60000",
                    "published_utc": "2026-12-25T08:00:00Z",
                    "official_url": "https://zakupki.gov.ru/example",
                    "notice_sha256": SHA,
                    "revision": 1,
                    "filter_result": "IN",
                    "review_reasons": [],
                }
            ],
        },
        "latest": {
            "publication_utc": "2026-12-28T09:31:00Z",
            "observed_at_utc": "2026-12-28T09:30:00Z",
            "status": "NO_WORK",
            "current_market_complete": False,
            "closed_through": "2026-12-27",
            "scope_regions": ["77", "78"],
            "scope_first_day": "2026-12-27",
            "scope_last_day": "2026-12-29",
        },
        "attempt": {
            "read_state": "OBSERVED",
            "status": "NO_WORK",
            "observed_at_utc": "2026-12-28T09:31:00Z",
        },
    }


def test_scoped_market_not_current_or_absence():
    req = MarketCandidatesRequest(correlation_id="t")
    out = market_candidates(lambda _: snapshot(), req, NOW)
    assert out["matched_count"] == 1 and out["current_market_complete"] is False
    assert (
        out["rows"][0]["source_revision"] == SHA
        and out["rows"][0]["official_live_status"] == "UNVERIFIED"
    )
    low = MarketCandidatesRequest(correlation_id="t", max_nmc_kopecks=100)
    out = market_candidates(lambda _: snapshot(), low, NOW)
    assert out["matched_count"] == 0 and out["market_absence_proven"] is False
    bad = snapshot()
    bad["projection"]["live_status_verified"] = True
    out = market_candidates(lambda _: bad, req, NOW)
    assert out["source_state"] == "UNAVAILABLE" and out["matched_count"] is None


def make_doc(root):
    root.chmod(0o700)

    def write(name, value):
        b = json.dumps(value, ensure_ascii=False).encode()
        file = root / name
        file.write_bytes(b)
        file.chmod(0o600)
        return hashlib.sha256(b).hexdigest()

    original = root / "public.bin"
    original.write_bytes(b"synthetic original")
    original.chmod(0o600)
    digest = hashlib.sha256(original.read_bytes()).hexdigest()
    inv = write(
        "SOURCE-INVENTORY.private.json",
        {
            "schema": "ta.chat-integration.case-source/1",
            "historical_original_verified": True,
            "current_live_status_verified": False,
            "inventory_complete_for_archived_notice": True,
            "law": "44fz",
            "notice_version": 1,
            "notice_sha256": SHA,
            "number": "12345",
            "official_url": "https://zakupki.gov.ru/example",
            "advertised_attachments": [
                {
                    "id": "doc1",
                    "name": "Public fixture",
                    "document_kind": "SPEC",
                    "url_sha256": "b" * 64,
                    "source_notice_sha256": SHA,
                }
            ],
        },
    )
    binary = write(
        "BINARY-RESULT.private.json",
        {
            "schema": "ta.case.original-files/1",
            "inventory_sha256": inv,
            "current_live_status_verified": False,
            "public_integration_exact_scope": True,
            "no_redirect_no_retry_no_credentials": True,
            "notice_sha256": SHA,
            "number": "12345",
            "observed_utc": "2026-12-28T09:00:00Z",
            "advertised": 1,
            "saved": 1,
            "all_advertised_originals_complete": True,
            "documents": [
                {
                    "id": "doc1",
                    "source_notice_sha256": SHA,
                    "url_sha256": "b" * 64,
                    "original_name": "Public fixture",
                    "kind": "SPEC",
                    "sha256": digest,
                    "disposition": "SAVED_ORIGINAL",
                    "http": 200,
                    "size_bytes": len(original.read_bytes()),
                    "stored_relative": "public.bin",
                }
            ],
        },
    )
    extract = write(
        "LOCAL-EXTRACTED.private.json",
        {
            "schema": "ta.case.local-document-extraction/1",
            "source_manifest_sha256": binary,
            "external_upload": False,
            "macro_execution": False,
            "number": "12345",
            "documents": [
                {
                    "id": "doc1",
                    "original_name": "Public fixture",
                    "sha256": digest,
                    "extraction_method": "fixture",
                    "lines": [
                        {"locator": "p:1", "text": "Public requirement 1"},
                        {"locator": "p:2", "text": "Public requirement 2"},
                    ],
                }
            ],
        },
    )
    return HeldCaseDocuments(HeldCasePins(root, inv, binary, extract))


def doc_request(**extra):
    return SourceDocumentsRequest(
        correlation_id="t", law="44", procedure_id="12345", source_revision=SHA, **extra
    )


def test_admitted_document_pages_and_original_custody(tmp_path):
    source = make_doc(tmp_path.resolve())
    m = source.read(doc_request(), NOW)
    assert (
        m["saved"] == 1
        and m["required_packet_complete"] is None
        and m["extract"] is None
    )
    r = source.read(doc_request(document_id="doc1", limit=1), NOW)["extract"]
    assert r["next_offset"] == 1 and r["lines"][0]["locator"] == "p:1"
    assert len(r["lines"][0]["text_sha256"]) == 64
    assert str(tmp_path) not in json.dumps(m) and str(tmp_path) not in json.dumps(r)
    end = source.read(doc_request(document_id="doc1", offset=1), NOW)["extract"]
    assert end["next_offset"] is None and end["total_local_lines"] == 2
    (tmp_path / "public.bin").write_bytes(b"tampered")
    assert source.read(doc_request(), NOW)["source_state"] == "UNAVAILABLE"


def test_tools_use_only_read_port_not_database(tmp_path):
    document_source = make_doc(tmp_path.resolve())

    def no_db():
        raise AssertionError("source read must not open DB")

    svc = ChatTenderService(
        binding=OwnerBinding("arc-owner", "arvectum", "fixture"),
        session_factory=no_db,
        clock=lambda: NOW,
        catalog_raw=CAT,
        market_reader=lambda _: snapshot(),
        source_documents=document_source,
    )
    owner = VerifiedTransportPrincipal("arc-owner", frozenset({"arc:read"}))
    a = svc.invoke(
        operation="tender_market_candidates",
        request={"correlation_id": "t"},
        principal=owner,
    )
    assert a["state"] == "READBACK_PASS" and a["data"]["matched_count"] == 1
    r = svc.invoke(
        operation="tender_source_documents",
        request=doc_request().model_dump(mode="json"),
        principal=owner,
    )
    assert r["state"] == "READBACK_PASS" and r["data"]["saved"] == 1
    bad = doc_request().model_dump(mode="json")
    bad["source_revision"] = "b" * 64
    assert (
        svc.invoke(operation="tender_source_documents", request=bad, principal=owner)[
            "state"
        ]
        == "NOT_FOUND"
    )
    bad["path"] = "/secret"
    assert (
        svc.invoke(operation="tender_source_documents", request=bad, principal=owner)[
            "state"
        ]
        == "INVALID_REQUEST"
    )
