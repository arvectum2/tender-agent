"""Internal append-only edition observations. No fetching or external route.

Caller supplies independently held page and download receipt pins from an
approved acquisition path. A hash alone establishes no source authority.
"""
from __future__ import annotations

import hashlib
import json
import re
from dataclasses import dataclass
from datetime import UTC, datetime
from pathlib import Path
from urllib.parse import parse_qs, urlsplit
from zoneinfo import ZoneInfo

from sqlalchemy import select
from sqlalchemy.exc import IntegrityError

from src.tender_research.document_store import _original_file_problem
from src.tender_research.errors import DocumentIdentityConflictError
from src.tender_research.models import (
    ProcurementDocumentEditionLink,
    ProcurementRawArtifact,
    ProcurementTender,
    ProcurementTenderDocument,
)
from src.tender_research.providers.public_44fz_search import (
    _build_documents_url,
    _select_current_revision_document_links,
)
from src.tender_research.rag.missing_attachments import _official_url
from src.tender_research.retained_public_page import (
    MAX_PAGE_BYTES,
    _verify,
    public_page_name,
)

_SHA = re.compile(r"[0-9a-f]{64}", re.ASCII)


def sha(raw: bytes) -> str:
    return hashlib.sha256(raw).hexdigest()


def _digest(value) -> str:
    raw = json.dumps(value, ensure_ascii=True, sort_keys=True, separators=(",", ":")).encode("ascii")
    return sha(raw)


def _pin(raw, expected, limit):
    if (type(raw) is not bytes or type(limit) is not int or not 0 < len(raw) <= limit
            or not isinstance(expected, str) or not _SHA.fullmatch(expected)
            or sha(raw) != expected):
        raise ValueError("held edition evidence mismatch")


def _pairs(items):
    result = {}
    for k, v in items:
        if k in result:
            raise ValueError("duplicate receipt field")
        result[k] = v
    return result


@dataclass(frozen=True)
class HeldEditionReceipt:
    registry: str
    page_url: str
    page_bytes: bytes
    held_page_sha256: str
    receipt_bytes: bytes
    held_receipt_sha256: str
    attachment_bytes: bytes


def edition_inventory(*, registry, page_url, page_bytes, page_sha256):
    if (not isinstance(registry, str) or not re.fullmatch(r"[0-9]{19}", registry, flags=re.ASCII)
            or not isinstance(page_url, str) or not _official_url(page_url, registry=registry)
            or not urlsplit(page_url).path.endswith("/documents.html")):
        raise ValueError("unbound 44-FZ document page")
    _pin(page_bytes, page_sha256, MAX_PAGE_BYTES)
    links, _, selection = _select_current_revision_document_links(page_bytes.decode("utf-8", "strict"), page_url)
    active = selection.get("active_revision")
    if (selection.get("status") != "active_revision_selected" or selection.get("requires_review") is not False
            or not isinstance(active, dict) or type(active.get("revision")) is not int
            or active["revision"] <= 0 or not active.get("publication_timestamp")
            or not isinstance(active.get("source_url"), str)
            or not _official_url(active["source_url"], registry=registry)
            or not 0 < len(links) <= 512):
        raise ValueError("notice edition not identified")
    edition = {
        "registry": registry, "revision": active["revision"],
        "published": active["publication_timestamp"], "source_url": active["source_url"],
    }
    items = {}
    for link in links:
        ident = (link.raw or {}).get("uid")
        name = link.file_name or link.title
        if (not isinstance(ident, str) or not 0 < len(ident) <= 256 or not name
                or not _official_url(link.url)
                or parse_qs(urlsplit(link.url).query).get("uid") != [ident]
                or ident.casefold() in items):
            raise ValueError("unbound or ambiguous attachment")
        items[ident.casefold()] = {"uid": ident, "url": link.url, "name": name}
    return edition, items, _digest(edition), _digest({"edition": edition, "attachments": items})


def qualify_reuse(*, evidence: HeldEditionReceipt, tender_id: str, maximum_original_bytes: int,
                  cutoff: datetime | None = None) -> dict:
    """Validate source manifest and exact original bytes before persistence."""
    if type(evidence) is not HeldEditionReceipt:
        raise ValueError("held receipt required")
    edition, items, key, manifest = edition_inventory(
        registry=evidence.registry, page_url=evidence.page_url,
        page_bytes=evidence.page_bytes, page_sha256=evidence.held_page_sha256)
    _pin(evidence.receipt_bytes, evidence.held_receipt_sha256, 65536)
    rec = json.loads(evidence.receipt_bytes.decode("utf-8", "strict"), object_pairs_hook=_pairs)
    fields = {"schema", "registry", "source_page_sha256", "edition_key", "manifest_sha256",
              "uid", "final_url", "status", "sha256", "size", "observed_at", "direct_no_redirect"}
    if (not isinstance(rec, dict) or set(rec) != fields
            or rec["schema"] != "ta.eis-attachment-observation/1"
            or rec["registry"] != evidence.registry or rec["source_page_sha256"] != evidence.held_page_sha256
            or rec["edition_key"] != key or rec["manifest_sha256"] != manifest
            or type(rec["status"]) is not int or rec["status"] != 200 or rec["direct_no_redirect"] is not True
            or not isinstance(rec["uid"], str) or rec["uid"].casefold() not in items
            or type(rec["size"]) is not int or rec["size"] != len(evidence.attachment_bytes)
            or not isinstance(rec["observed_at"], str)):
        raise ValueError("download receipt does not bind the observed edition")
    item = items[rec["uid"].casefold()]
    if rec["uid"] != item["uid"] or rec["final_url"] != item["url"]:
        raise ValueError("download source identity mismatch")
    at = datetime.fromisoformat(rec["observed_at"])
    # Only the stock exact Moscow-time indicator is currently admitted.
    # A bare or ambiguous publication instant cannot grant reuse authority.
    published = None
    for fmt in ("%d.%m.%Y %H:%M (МСК)", "%d.%m.%Y %H:%M:%S (МСК)"):
        try:
            published = datetime.strptime(edition["published"], fmt).replace(tzinfo=ZoneInfo("Europe/Moscow"))
            break
        except ValueError:
            pass
    if (at.utcoffset() is None or published is None or at < published
            or (cutoff is not None and (cutoff.utcoffset() is None or at > cutoff))):
        raise ValueError("download receipt clock unbound")
    _pin(evidence.attachment_bytes, rec["sha256"], maximum_original_bytes)
    return {
        "tender_id": tender_id, "edition_key": key, "attachment_key": _digest(item["uid"].casefold()),
        "original_sha256": rec["sha256"], "original_size": rec["size"],
        "source_page_sha256": evidence.held_page_sha256, "receipt_sha256": evidence.held_receipt_sha256,
        "manifest_sha256": manifest,
        "observation": {"edition": edition, "attachment": item, "source_page_url": evidence.page_url,
                        "receipt_utf8": evidence.receipt_bytes.decode("utf-8")},
        "observed_at": at,
    }


def record_reuse(session, tender, evidence: HeldEditionReceipt, *, source_root: Path, maximum_original_bytes: int):
    """Internal authorized transaction; no commit or mutation of originals.

    Caller supplies the private canonical source root, not a transport argument.
    """
    registered = session.scalars(select(ProcurementTender).where(
        ProcurementTender.id == tender.id).with_for_update()).one_or_none()
    if registered is not tender or (tender.source != "eis" or tender.law_type != "44fz"
            or tender.external_id != evidence.registry or tender.registry_number != evidence.registry):
        raise ValueError("cross-tender edition evidence")
    values = qualify_reuse(evidence=evidence, tender_id=tender.id,
                           maximum_original_bytes=maximum_original_bytes, cutoff=datetime.now(UTC))
    page = session.scalars(select(ProcurementRawArtifact).where(
        ProcurementRawArtifact.sha256 == values["source_page_sha256"]).with_for_update()).one_or_none()
    if (page is None or page.tender_id != tender.id or page.artifact_type != "public_detail_documents"
            or page.source != "external_public_44fz" or page.size_bytes != len(evidence.page_bytes)
            or not isinstance(page.raw_meta, dict) or page.raw_meta.get("registry_number") != evidence.registry
            or not isinstance(page.raw_meta.get("card_url"), str)
            or not _official_url(page.raw_meta["card_url"], registry=evidence.registry)
            or _build_documents_url(page.raw_meta["card_url"], evidence.registry) != evidence.page_url):
        raise ValueError("retained source page not admitted")
    directory = source_root / "tenders" / "eis" / evidence.registry / "raw"
    page_path = Path(page.local_path)
    if page_path not in {
        directory / "public_detail_documents.html",
        directory / public_page_name("public_detail_documents", page.sha256),
    }:
        raise ValueError("source page path not admitted")
    _verify(page_path, evidence.page_bytes, directory)
    original = session.scalars(select(ProcurementTenderDocument).where(
        ProcurementTenderDocument.tender_id == tender.id,
        ProcurementTenderDocument.sha256 == values["original_sha256"]).with_for_update()).one_or_none()
    original_dir = directory.parent / "documents" / "original"
    if (original is None or original.download_status != "downloaded" or original.size_bytes != values["original_size"]
            or not original.local_path):
        raise ValueError("canonical original unavailable or changed")
    location = Path(original.local_path)
    if (location.parent != original_dir or location.resolve() != location
            or _original_file_problem(original, maximum_original_bytes) is not None):
        raise ValueError("canonical original unavailable or changed")

    def existing():
        return session.scalars(select(ProcurementDocumentEditionLink).where(
            ProcurementDocumentEditionLink.tender_id == tender.id,
            ProcurementDocumentEditionLink.edition_key == values["edition_key"],
            ProcurementDocumentEditionLink.attachment_key == values["attachment_key"])).one_or_none()

    def check(row):
        fields = ("original_sha256", "original_size", "manifest_sha256")
        source = ("edition", "attachment", "source_page_url")
        if (any(getattr(row, k) != values[k] for k in fields)
                or any(row.observation.get(k) != values["observation"][k] for k in source)):
            raise DocumentIdentityConflictError("Existing edition link differs; preserve and review")
        return row

    prior = existing()
    if prior is not None:
        return check(prior)
    try:
        with session.begin_nested():
            row = ProcurementDocumentEditionLink(**values)
            session.add(row)
            session.flush()
        return row
    except IntegrityError:
        prior = existing()
        if prior is None:
            raise
        return check(prior)
