from __future__ import annotations

import hashlib
import json
import os
import re
import ssl
import stat
import tempfile
import urllib.request
from pathlib import Path
from uuid import UUID
from urllib.request import HTTPSHandler, ProxyHandler, build_opener

from src.shared.network.http_client import create_urllib_context, create_urllib_opener
from src.tender_research.config import TenderResearchConfig
from src.tender_research.eis_access import (
    AccessFailure,
    attachment_reason,
    eis_url,
    exception_reason,
    http_reason,
    observe,
)
from src.tender_research.models import ProcurementTender
from src.tender_research.providers.public_223fz_search import (
    is_official_223_file_url,
    official_223_file_identity,
    parse_223fz_detail,
    source_bound_223_documents_url,
)
from src.tender_research.providers.ri223_rar_members import (
    Ri223RarError,
    extract_ri223_rar_members,
    is_ri223_rar_document,
)
from src.tender_research.public_44_attachment_revision import revision_context
from src.tender_research.repository import TenderRepository


def _is_public_223_document(doc) -> bool:
    meta = getattr(doc, "raw_meta", None)
    return isinstance(meta, dict) and meta.get("source") == "external_public_223fz_detail"


def _is_public_223_review_document(doc) -> bool:
    if not _is_public_223_document(doc):
        return False
    meta = doc.raw_meta
    page = meta.get("revision_source_url")
    digest = meta.get("source_page_sha256")
    return (meta.get("revision") == "public_guid_unverified"
            and meta.get("active_revision_verified") is False
            and isinstance(page, str) and source_bound_223_documents_url(page, None) == page
            and meta.get("card_url") == page
            and isinstance(digest, str) and bool(re.fullmatch(r"[a-f0-9]{64}", digest))
            and isinstance(meta.get("raw"), dict)
            and meta["raw"].get("revision_review_required") is True)


def _retained_223_attachment_scope(repo, tender, doc, data_dir: str) -> bool:
    """Recheck retained bytes and file identity before ordinary retrieval/reuse."""
    from sqlalchemy import select

    from src.tender_research.archive_review_store import _verified_bytes
    from src.tender_research.models import ProcurementRawArtifact
    from src.tender_research.retained_public_page import MAX_PAGE_BYTES

    meta = doc.raw_meta
    page = meta["revision_source_url"]
    digest = meta["source_page_sha256"]
    number = tender.registry_number or ""
    identity = official_223_file_identity(doc.file_url or "")
    if (tender.law_type != "223fz" or source_bound_223_documents_url(page, number) != page
            or identity is None or doc.source_document_id != ":".join(identity)):
        return False
    artifact = repo._session.scalars(select(ProcurementRawArtifact).where(
        ProcurementRawArtifact.tender_id == tender.id,
        ProcurementRawArtifact.sha256 == digest,
        ProcurementRawArtifact.source == "external_public_223fz",
        ProcurementRawArtifact.artifact_type == "public_detail_common_info",
    )).one_or_none()
    if (artifact is None or artifact.raw_meta != {"registry_number": number, "card_url": page, "source_url": page}):
        return False
    path = Path(artifact.local_path)
    try:
        if not path.resolve().is_relative_to(Path(data_dir).resolve()):
            return False
        html = _verified_bytes(path, digest, MAX_PAGE_BYTES).decode("utf-8")
        detail = parse_223fz_detail(html, page, number)
    except (OSError, ValueError):
        return False
    return (detail.raw.get("attachment_scope_structurally_observed") is True
            and len([link for link in detail.document_links
                     if link.url == doc.file_url and link.file_name == doc.file_name]) == 1)


def _public_223_provenance_problem(repo, tender, doc, data_dir: str | None) -> str | None:
    """Common read-only gate for public 223 originals before download or RAG reuse."""
    if not (_is_public_223_document(doc) or getattr(tender, "source", None) == "external_public_223fz"):
        return None
    if not _is_public_223_review_document(doc) or repo is None or not data_dir:
        return "public 223 provenance requires review"
    identity, _ = repo._compute_identity_hash(doc.tender_id, {
        "source_document_id": doc.source_document_id, "file_url": doc.file_url,
        "file_name": doc.file_name, "size_bytes": doc.size_bytes,
        "content_type": doc.content_type, "raw_meta": doc.raw_meta,
    })
    if not identity or doc.document_identity_hash != identity:
        return "public 223 document identity changed"
    with repo._session.no_autoflush:
        if not _retained_223_attachment_scope(repo, tender, doc, data_dir):
            return "public 223 retained attachment scope unconfirmed"
    return None


def _read_public_223_original(
    doc, max_bytes: int, *, archive_review_only: bool = False
) -> bytes:
    """Restricted public fallback: no redirects, no unverified HTML as original."""
    if not is_official_223_file_url(doc.file_url):
        raise ValueError("223-FZ public original URL rejected")
    # Conservative binary-only fallback. Text/unknown formats and archive
    # members without source-bound extraction stay in manual review.
    signatures = {
        ".pdf": (b"%PDF-",),
        ".doc": (bytes.fromhex("d0cf11e0a1b11ae1"),),
        ".xls": (bytes.fromhex("d0cf11e0a1b11ae1"),),
        ".docx": (b"PK\x03\x04",),
        ".xlsx": (b"PK\x03\x04",),
        ".zip": (b"PK\x03\x04",),
    }
    if archive_review_only:
        signatures = {".7z": (b"7z\xbc\xaf\x27\x1c",)}
    expected = signatures.get(Path(doc.file_name).suffix.lower())
    if not expected:
        raise ValueError("223-FZ public original format requires review")
    req = urllib.request.Request(
        doc.file_url,
        headers={
            "Accept": "*/*",
            "Accept-Encoding": "identity",
            "User-Agent": "Mozilla/5.0 (Macintosh; Intel Mac OS X 10_15_7) AppleWebKit/605.1.15 Safari/605.1.15",
        },
    )
    opener = create_urllib_opener(
        doc.file_url, follow_redirects=False, source_direct_connection=True
    )
    with opener.open(req, timeout=30) as response:
        if response.status != 200:
            reason = http_reason(response.status)
            if reason:
                raise AccessFailure(
                    observe(
                        reason,
                        channel="public_http",
                        stage="attachment",
                        status=response.status,
                        retry_after=response.headers.get("Retry-After"),
                    )
                )
            raise ValueError("223-FZ public original response rejected")
        content_type = response.headers.get("Content-Type", "")
        content = response.read(max_bytes + 1)
    reason = attachment_reason(content, content_type)
    if reason:
        raise AccessFailure(
            observe(
                reason,
                channel="public_http",
                stage="attachment",
                status=200,
                body=content,
            )
        )
    if not content or len(content) > max_bytes:
        raise ValueError("223-FZ public original size rejected")
    if not content.startswith(expected):
        raise ValueError("223-FZ public original format requires review")
    return content


def download_tender_documents(
    repo: TenderRepository,
    tender: ProcurementTender,
    config: TenderResearchConfig,
) -> dict[str, int]:
    tender_dir = _tender_doc_dir(config.data_dir, tender.source, tender.external_id)
    doc_dir = tender_dir / "documents" / "original"
    doc_dir.mkdir(parents=True, exist_ok=True)

    documents = tender.documents
    max_bytes = config.document_download_max_size_mb * 1024 * 1024
    downloaded = 0
    failed = 0
    expanded = 0
    for doc in list(documents):
        provenance_issue = _public_223_provenance_problem(
            repo, tender, doc, config.data_dir
        )
        if provenance_issue is not None:
            _block_unverified_original(repo, doc, provenance_issue)
            failed += 1
            continue
        if doc.download_status == "downloaded":
            # Never trust a historical database status without verifying its
            # captured original. A missing/replaced file must not reach RAG.
            issue = _original_file_problem(doc, max_bytes)
            if issue is not None:
                _block_unverified_original(repo, doc, issue)
                failed += 1
                continue
            downloaded += 1
            expanded += _expand_source_bound_ri223_rar(repo, doc, doc_dir)
            continue
        if not doc.file_url:
            doc.download_status = "skipped"
            doc.error_message = "No file_url"
            repo._session.flush()
            continue
        local_path = doc_dir / _safe_filename(doc.file_name, doc.id)
        if revision_context(doc.raw_meta) is not None:
            # Paths for distinctly registered versioned attachments must not
            # depend on a display name reused by several notice editions.
            try:
                doc_id = str(UUID(str(doc.id)))
            except (ValueError, TypeError):
                doc_id = None
            if doc_id != str(doc.id):
                _block_unverified_original(repo, doc, "invalid versioned document identity")
                failed += 1
                continue
            suffix = Path(doc.file_name).suffix.lower()
            suffix = suffix if re.fullmatch(r"\.[a-z0-9]{1,12}", suffix, flags=re.ASCII) else ".bin"
            new_path = doc_dir / (doc_id + suffix)
            if (not new_path.exists() and not new_path.is_symlink() and doc.sha256
                    and _original_file_problem(doc, max_bytes, path=local_path) is None):
                # Reuse a truly pinned preexisting original; do not rewrite it.
                new_path = local_path
            local_path = new_path
        if local_path.exists() or local_path.is_symlink():
            # A previously interrupted write or colliding filename is not
            # proof of a source original. Only a pinned, matching hash may
            # be reused; never overwrite an unverified cached path.
            issue = _original_file_problem(doc, max_bytes, path=local_path)
            if issue is not None:
                _block_unverified_original(repo, doc, issue)
                failed += 1
                continue
            doc = _mark_downloaded(repo, doc, local_path)
            repo._session.flush()
            downloaded += 1
            expanded += _expand_source_bound_ri223_rar(repo, doc, doc_dir)
            continue
        try:
            if _is_public_223_review_document(doc):
                content = _read_public_223_original(doc, max_bytes)
            else:
                req = urllib.request.Request(
                    doc.file_url,
                    headers={"User-Agent": "ArvectumTenderResearch/0.1"},
                )
                opener = _build_url_opener(doc.file_url, config)
                with opener.open(req, timeout=30) as resp:
                    # Reads at most the configured limit plus one byte.
                    content = resp.read(max_bytes + 1)
                    if eis_url(doc.file_url):
                        status = getattr(resp, "status", 200)
                        reason = http_reason(status) or attachment_reason(
                            content,
                            getattr(resp, "headers", {}).get("Content-Type", ""),
                            file_name=doc.file_name,
                            pinned_sha256=doc.sha256,
                        )
                        if reason:
                            raise AccessFailure(
                                observe(
                                    reason,
                                    channel="public_http",
                                    stage="attachment",
                                    status=status,
                                    body=content,
                                    retry_after=getattr(resp, "headers", {}).get(
                                        "Retry-After"
                                    ),
                                )
                            )

            if len(content) > max_bytes:
                doc.download_status = "skipped"
                doc.error_message = f"File too large: >{max_bytes} bytes"
                repo._session.flush()
                failed += 1
                continue
            if not content:
                _block_unverified_original(repo, doc, "empty download")
                failed += 1
                continue
            if doc.sha256 and hashlib.sha256(content).hexdigest() != doc.sha256:
                _block_unverified_original(
                    repo, doc, "download hash differs from pinned original"
                )
                failed += 1
                continue
            if doc.size_bytes is not None and len(content) != doc.size_bytes:
                _block_unverified_original(
                    repo, doc, "download length differs from source metadata"
                )
                failed += 1
                continue
            # Publish completed bytes atomically and exclusively: crashes
            # leave no trusted partial original, races never clobber files.
            with tempfile.NamedTemporaryFile(
                prefix=".source-", dir=doc_dir, delete=False
            ) as tmp:
                staged = Path(tmp.name)
                try:
                    tmp.write(content)
                    tmp.flush()
                    os.fsync(tmp.fileno())
                except BaseException:
                    staged.unlink(missing_ok=True)
                    raise
            try:
                os.link(staged, local_path)
            finally:
                staged.unlink(missing_ok=True)
            doc = _mark_downloaded(repo, doc, local_path)
            repo._session.flush()
            downloaded += 1
            expanded += _expand_source_bound_ri223_rar(repo, doc, doc_dir)
        except AccessFailure as e:
            doc.download_status = "failed"
            doc.error_message = "EIS_ACCESS " + json.dumps(
                e.observation, sort_keys=True
            )
            repo._session.flush()
            failed += 1
            # Do not repeatedly request the remaining attachments after a source refusal.
            break
        except (
            urllib.error.HTTPError,
            urllib.error.URLError,
            TimeoutError,
            ssl.SSLError,
        ) as e:
            doc.download_status = "failed"
            if eis_url(doc.file_url):
                code = e.code if isinstance(e, urllib.error.HTTPError) else None
                headers = e.headers if isinstance(e, urllib.error.HTTPError) else None
                evidence = observe(
                    exception_reason(e),
                    channel="public_http",
                    stage="attachment",
                    status=code,
                    retry_after=headers.get("Retry-After") if headers else None,
                )
                doc.error_message = "EIS_ACCESS " + json.dumps(evidence, sort_keys=True)
                repo._session.flush()
                failed += 1
                break
            doc.error_message = str(e)
            repo._session.flush()
            failed += 1
        except Exception as e:  # noqa: BLE001 - isolated legacy downloader boundary
            doc.download_status = "failed"
            doc.error_message = str(e)
            repo._session.flush()
            failed += 1
    if expanded:
        # SQLAlchemy may have cached tender.documents before child insertion.
        repo._session.flush()
        repo._session.expire(tender, ["documents"])
    return {"downloaded": downloaded, "failed": failed}


def _expand_source_bound_ri223_rar(repo: TenderRepository, document, doc_dir: Path) -> int:
    if not is_ri223_rar_document(document) or not document.local_path:
        return 0
    evidence = document.raw_meta["evidence"]
    document.text_extraction_status = "unsupported"  # The container is never "extracted text".
    if document.raw_meta.get("rar_analysis", {}).get("status") == "CHILDREN_REGISTERED":
        return 0
    try:
        members = extract_ri223_rar_members(Path(document.local_path))
    except Ri223RarError as exc:
        document.raw_meta = {
            **document.raw_meta,
            "rar_analysis": {"status": "NEEDS_REVIEW", "reason": str(exc),
                             "content_analysis_complete": False},
        }
        repo._session.flush()
        return 0

    parent_sha256 = document.sha256 or hashlib.sha256(Path(document.local_path).read_bytes()).hexdigest()
    for member in members:
        member_hash = hashlib.sha256(member.content).hexdigest()
        path_hash = hashlib.sha256(member.path.encode("utf-8")).hexdigest()
        inner_stored = f"ri223-{parent_sha256[:12]}-{path_hash[:16]}{Path(member.filename).suffix.lower()}"
        local_path = doc_dir / inner_stored
        if local_path.is_file() and hashlib.sha256(local_path.read_bytes()).hexdigest() != member_hash:
            raise ValueError("Stored RI223 archive member changed content; reconciliation required")
        if not local_path.exists():
            local_path.write_bytes(member.content)
        repo.upsert_document({
            "tender_id": document.tender_id,
            "source_document_id": f"{document.source_document_id or document.id}/rar/{path_hash}",
            "file_name": member.filename,
            "file_url": None,
            "local_path": str(local_path),
            "size_bytes": len(member.content),
            "sha256": member_hash,
            "download_status": "downloaded",
            "text_extraction_status": "pending",
            "content_type": "application/octet-stream",
            "raw_meta": {
                "source_regime": "223fz",
                "source": "RI223_RAR_MEMBER",
                "parent_document_id": document.id,
                "parent_document_source_id": document.source_document_id,
                "parent_archive_sha256": parent_sha256,
                "archive_member": member.path,
                "evidence": evidence,
                "content_analysis_complete": False,
            },
        })
    document.raw_meta = {
        **document.raw_meta,
        "rar_analysis": {"status": "CHILDREN_REGISTERED",
                         "member_count": len(members),
                         "content_analysis_complete": False},
    }
    repo._session.flush()
    return len(members)


def source_originals_not_ready(tender, max_bytes: int, *, repo=None, data_dir: str | None = None) -> str | None:
    """Read-only integrity gate before directly using an existing RAG index.

    A verified vector collection alone does not establish that its source
    originals still exist or match the retained source-document bytes.
    """
    docs = getattr(tender, "documents", ())
    source = getattr(tender, "source", None)
    source_bound = source in {"eis", "external_public_44fz", "external_public_223fz"}
    for doc in docs:
        provenance_issue = _public_223_provenance_problem(repo, tender, doc, data_dir)
        if provenance_issue is not None:
            return "Source original integrity failed: " + provenance_issue
        status = getattr(doc, "download_status", None)
        error = getattr(doc, "error_message", None)
        if status == "failed" and isinstance(error, str) and error.startswith(
            "Original integrity failed:"
        ):
            return "Source original integrity failed; rerun approved document preparation"
        if not source_bound:
            continue
        if status == "downloaded":
            issue = _original_file_problem(doc, max_bytes)
            if issue is not None:
                return "Source original integrity failed: " + issue
        elif getattr(doc, "file_url", None):
            return "Source document inventory includes an unverified original"
    if source_bound and not docs:
        return "Source document inventory has no originals"
    return None


def _original_file_problem(doc, max_bytes: int, *, path: Path | None = None) -> str | None:
    """Check the existing original without fetching or trusting a DB status."""
    if not doc.sha256 or len(doc.sha256) != 64:
        return "missing pinned original SHA-256"
    original = path if path is not None else Path(doc.local_path) if doc.local_path else None
    if original is None or original.is_symlink() or not original.is_file():
        return "original file missing or symlinked"
    if type(max_bytes) is not int or max_bytes <= 0:
        return "invalid original size limit"

    def identity(info):
        return (
            info.st_dev, info.st_ino, info.st_mode, info.st_size,
            info.st_mtime_ns, info.st_ctime_ns,
        )

    try:
        named_before = original.stat(follow_symlinks=False)
        fd = os.open(original, os.O_RDONLY | os.O_NOFOLLOW | os.O_NONBLOCK)
        with os.fdopen(fd, "rb", buffering=0) as stream:
            before = os.fstat(stream.fileno())
            if not stat.S_ISREG(before.st_mode) or identity(named_before) != identity(before):
                return "original identity changed"
            size = before.st_size
            if not 0 < size <= max_bytes:
                return "original file empty or beyond size limit"
            if doc.size_bytes is not None and size != doc.size_bytes:
                return "original recorded length mismatch"
            digest = hashlib.sha256()
            total = 0
            # Read at most the pinned length plus one byte. Never chase a
            # growing file and never accept an initial stat as actual length.
            while total <= size:
                chunk = stream.read(min(1024 * 1024, size + 1 - total))
                if not chunk:
                    break
                total += len(chunk)
                if total > size or total > max_bytes:
                    return "original actual length exceeded"
                digest.update(chunk)
            after = os.fstat(stream.fileno())
            named_after = original.stat(follow_symlinks=False)
            if total != size or identity(before) != identity(after) or identity(after) != identity(named_after):
                return "original identity or length changed during read"
            if digest.hexdigest() != doc.sha256:
                return "original SHA-256 mismatch"
    except OSError:
        return "original file unreadable"
    return None


def _block_unverified_original(repo: TenderRepository, doc, issue: str) -> None:
    doc.download_status = "failed"
    doc.text_extraction_status = "failed"
    doc.error_message = "Original integrity failed: " + issue
    repo._session.flush()


def _mark_downloaded(repo: TenderRepository, doc, path: Path):
    downloaded_doc = repo.upsert_document({
        "tender_id": doc.tender_id,
        "source_document_id": doc.source_document_id,
        "file_name": doc.file_name,
        "file_url": doc.file_url,
        "local_path": str(path),
        "content_type": doc.content_type,
        "size_bytes": path.stat().st_size,
        "sha256": hashlib.sha256(path.read_bytes()).hexdigest(),
        "download_status": "downloaded",
        "text_extraction_status": doc.text_extraction_status,
        "extracted_text_path": doc.extracted_text_path,
        "extracted_text_chars": doc.extracted_text_chars,
        "raw_meta": doc.raw_meta,
        "error_message": None,
    })
    return downloaded_doc


def _tender_doc_dir(base_data_dir: str, source: str, external_id: str) -> Path:
    return Path(base_data_dir) / "tenders" / source / _safe_dirname(external_id)


def _build_url_opener(url: str, config: TenderResearchConfig):
    ssl_ctx, should_bypass = create_urllib_context(url)
    if should_bypass:
        return build_opener(HTTPSHandler(context=ssl_ctx), ProxyHandler({}))
    return build_opener(HTTPSHandler(context=ssl_ctx))


def _safe_filename(name: str, fallback_id: str) -> str:
    name = name.replace(" ", "_")
    name = "".join(c for c in name if c.isalnum() or c in "._-")
    if not name:
        return fallback_id
    return name[:200]


def _safe_dirname(name: str) -> str:
    safe = "".join(c for c in name if c.isalnum() or c in "_-")
    return safe[:100] or "unknown"
