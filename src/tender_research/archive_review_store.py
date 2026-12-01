"""Explicit public 223-FZ archive review registration, outside searchable documents."""
from __future__ import annotations

import hashlib
import json
import os
import re
import tempfile
from pathlib import Path

from sqlalchemy import select

from src.shared.storage.gate import check_ingestion_allowed
from src.tender_research.models import ProcurementRawArtifact
from src.tender_research.providers.public_223_archive_review import (
    build_review_registration_plan,
    capture_review_inventory,
)
from src.tender_research.providers.public_223fz_search import (
    is_official_223_file_url,
    parse_223fz_detail,
    source_bound_223_documents_url,
)
from src.tender_research.repository import TenderRepository

ARTIFACT_TYPE = "public_223_archive_review"
SOURCE = "external_public_223fz"
MAX_PAGE_BYTES = 8 * 1024**2


def _sha(data: bytes) -> str:
    return hashlib.sha256(data).hexdigest()


def _verified_bytes(path: Path, digest: str, limit: int) -> bytes:
    if path.is_symlink() or not path.is_file() or not 0 < path.stat().st_size <= limit:
        raise ValueError("Review evidence file missing or invalid")
    with path.open("rb") as stream:
        data = stream.read(limit + 1)
    if len(data) > limit or _sha(data) != digest:
        raise ValueError("Review evidence file changed")
    return data


def register_public_archive_review(
    repo: TenderRepository, data_dir: str, *, tender_id: str, parent_document_id: str,
    expected_page_sha256: str, expected_archive_sha256: str,
) -> ProcurementRawArtifact:
    """Persist one complete review inventory after checking retained notice and original.

    The caller owns the transaction. No ordinary document/chunk rows or DP calls
    are created, and the parent download/analysis status is not advanced.
    """
    check_ingestion_allowed()
    if any(not isinstance(x, str) or not re.fullmatch(r"[0-9a-f]{64}", x)
           for x in (expected_page_sha256, expected_archive_sha256)):
        raise ValueError("Exact source and archive digests required")
    tender = repo.get_tender_by_id(tender_id)
    if (tender is None or tender.law_type != "223fz" or tender.source != "eis"
            or not re.fullmatch(r"[0-9]{11}", tender.registry_number or "")):
        raise ValueError("Review tender identity mismatch")
    parent = next((d for d in tender.documents if d.id == parent_document_id), None)
    meta = getattr(parent, "raw_meta", None)
    if (parent is None or not isinstance(meta, dict)
            or meta.get("source") != "external_public_223fz_detail"
            or not isinstance(meta.get("raw"), dict)
            or meta["raw"].get("revision_review_required") is not True
            or Path(parent.file_name).suffix.lower() != ".7z"
            or not parent.file_url or not is_official_223_file_url(parent.file_url)
            or (parent.sha256 and parent.sha256 != expected_archive_sha256)):
        raise ValueError("Review parent document identity mismatch")
    if "source_page_sha256" in meta and meta["source_page_sha256"] != expected_page_sha256:
        raise ValueError("Review source page digest differs from registered provenance")
    page_url = meta.get("card_url")
    if not isinstance(page_url, str) or source_bound_223_documents_url(page_url, tender.registry_number) != page_url:
        raise ValueError("Review notice identity mismatch")
    page = repo._session.scalars(select(ProcurementRawArtifact).where(
        ProcurementRawArtifact.tender_id == tender.id,
        ProcurementRawArtifact.sha256 == expected_page_sha256,
        ProcurementRawArtifact.source == SOURCE,
        ProcurementRawArtifact.artifact_type == "public_detail_common_info",
    )).one_or_none()
    if (page is None or not isinstance(page.raw_meta, dict)
            or page.raw_meta.get("registry_number") != tender.registry_number
            or page.raw_meta.get("card_url") != page_url or page.raw_meta.get("source_url") != page_url):
        raise ValueError("Retained source page identity mismatch")
    root = Path(data_dir).resolve()
    page_path = Path(page.local_path)
    if not page_path.resolve().is_relative_to(root):
        raise ValueError("Retained source path outside storage")
    html = _verified_bytes(page_path, expected_page_sha256, MAX_PAGE_BYTES).decode("utf-8")
    detail = parse_223fz_detail(html, page_url, tender.registry_number)
    detail.raw["requires_review"] = True
    for link in detail.document_links:
        if link.url == parent.file_url and link.file_name == parent.file_name:
            link.raw["revision_review_required"] = True
    receipt, members = capture_review_inventory(detail, parent.file_url, expected_archive_sha256=expected_archive_sha256)
    manifest_sha = receipt["manifest_sha256"]
    rows = build_review_registration_plan(receipt, members, expected_manifest_sha256=manifest_sha)
    payload = {"tender_id": tender.id, "parent_document_id": parent.id, "manifest": receipt, "members": rows}
    data = json.dumps(payload, sort_keys=True, ensure_ascii=False, separators=(",", ":")).encode()
    digest = _sha(data)
    out_dir = root / "review" / "public-223-archive" / tender.registry_number
    for directory in (root / "review", root / "review" / "public-223-archive", out_dir):
        if directory.is_symlink():
            raise ValueError("Review storage symlink rejected")
        directory.mkdir(exist_ok=True)
    path = out_dir / (digest + ".json")
    raw_meta = {"manifest_sha256": manifest_sha, "parent_document_id": parent.id,
                "member_count": len(rows), "status": "NEEDS_REVIEW",
                "revision_review_required": True, "index_authorized": False}
    existing = repo._session.scalars(select(ProcurementRawArtifact).where(
        ProcurementRawArtifact.sha256 == digest,
    )).one_or_none()
    if existing is not None:
        if (existing.tender_id != tender.id or existing.artifact_type != ARTIFACT_TYPE
                or existing.source != SOURCE or existing.local_path != str(path)
                or existing.raw_meta != raw_meta or existing.size_bytes != len(data)):
            raise ValueError("Review artifact identity conflict")
        _verified_bytes(path, digest, len(data))
        return existing
    if path.exists() or path.is_symlink():
        _verified_bytes(path, digest, len(data))
    else:
        with tempfile.NamedTemporaryFile(dir=out_dir, prefix=".review-", delete=False) as stream:
            stage = Path(stream.name)
            try:
                stream.write(data)
                stream.flush()
                os.fsync(stream.fileno())
            except BaseException:
                stage.unlink(missing_ok=True)
                raise
        try:
            os.link(stage, path)
        finally:
            stage.unlink(missing_ok=True)
    return repo.upsert_artifact({"tender_id": tender.id, "artifact_type": ARTIFACT_TYPE,
        "source": SOURCE, "local_path": str(path), "sha256": digest, "size_bytes": len(data),
        "content_type": "application/json", "raw_meta": raw_meta})
