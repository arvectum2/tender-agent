"""Narrow recovery evidence for public EIS 44-FZ DOCX and stored signed office ZIPs."""

from __future__ import annotations

import hashlib
import io
import os
import re
import stat
import zipfile
from datetime import UTC, datetime, timedelta
from pathlib import Path
from urllib.error import HTTPError
from urllib.request import (
    HTTPRedirectHandler,
    HTTPSHandler,
    ProxyHandler,
    Request,
    build_opener,
)

from src.shared.network.http_client import create_urllib_context
from src.tender_research.eis_access import (
    AccessFailure,
    AccessReason,
    attachment_reason,
    exception_reason,
    http_reason,
    observe,
)
from src.tender_research.rag.document_coverage import processing_gap
from src.tender_research.rag.missing_attachments import _official_url
from src.tender_research.rag.signed_zip import MAX_ENVELOPE, unwrap_signed_office


def digest(content):
    return hashlib.sha256(content).hexdigest()


def validate_docx(content):
    _validate_office(content, ".docx")


def _validate_office(content, extension):
    required = {".docx": "word/document.xml", ".xlsx": "xl/workbook.xml"}
    if extension not in required:
        raise ValueError("unsupported office member")
    if not 0 < len(content) <= MAX_ENVELOPE:
        raise ValueError("office source outside bounded size")
    try:
        with zipfile.ZipFile(io.BytesIO(content)) as package:
            entries = package.infolist()
            names = {x.filename for x in entries}
            if (
                len(entries) > 2048
                or len(names) != len(entries)
                or not {"[Content_Types].xml", required[extension]} <= names
                or sum(x.file_size for x in entries) > 100 * 1024**2
            ):
                raise ValueError("invalid office package")
            for x in entries:
                p = Path(x.filename)
                if (
                    p.is_absolute()
                    or ".." in p.parts
                    or "\\" in x.filename
                    or ":" in x.filename
                    or x.flag_bits & 1
                    or stat.S_IFMT(x.external_attr >> 16)
                    not in {0, stat.S_IFREG, stat.S_IFDIR}
                ):
                    raise ValueError("unsafe office member")
    except zipfile.BadZipFile as exc:
        raise ValueError("not an office package") from exc


class OfficialRedirect(HTTPRedirectHandler):
    def __init__(self, *, reject: bool = False):
        super().__init__()
        self.reject = reject

    def redirect_request(self, req, fp, code, msg, headers, newurl):
        if self.reject:
            return None
        if not _official_url(newurl):
            raise ValueError("off-source document redirect")
        return super().redirect_request(req, fp, code, msg, headers, newurl)


def _attachment_failure(reason, *, status=None, body=None, retry_after=None):
    return AccessFailure(
        observe(
            reason,
            channel="public_http",
            stage="attachment",
            status=status,
            body=body,
            retry_after=retry_after,
        )
    )


def _http_attachment_failure(status, headers):
    if type(status) is not int or not 100 <= status <= 599 or status == 200:
        return _attachment_failure(AccessReason.TRANSPORT)
    retry = headers.get("Retry-After") if headers is not None else None
    return _attachment_failure(
        http_reason(status) or AccessReason.HTTP_OTHER, status=status, retry_after=retry
    )


def fetch_docx(url, config, *, capture=None):
    if capture is None:
        return _fetch_docx(url, config)
    from src.tender_research.edition_capture import PreparedEditionCapture
    if type(capture) is not PreparedEditionCapture:
        raise ValueError("unbound prepared capture")
    reservation = capture.reserve_transport(url)
    try:
        return _fetch_docx(url, config, capture=capture, reservation=reservation)
    finally:
        capture.finish_transport(reservation)


def _fetch_docx(url, config, *, capture=None, reservation=None):
    if not _official_url(url):
        raise ValueError("unbound official document URL")
    limit = min(MAX_ENVELOPE, config.document_download_max_size_mb * 1024**2)
    if capture is not None:
        limit = min(limit, capture.maximum_original_bytes)
    try:
        ssl_ctx, bypass = create_urllib_context(url)
        if capture is not None and not bypass:
            raise ValueError("prepared capture requires existing authorized direct route")
        handlers = [HTTPSHandler(context=ssl_ctx), OfficialRedirect(reject=capture is not None)]
        if bypass:
            handlers.append(ProxyHandler({}))
        with build_opener(*handlers).open(
            Request(url, headers={"User-Agent": "ArvectumTenderResearch/0.1"}),
            timeout=30,
        ) as response:
            final_url = response.geturl()
            if not _official_url(final_url) or (capture is not None and final_url != url):
                raise ValueError("unbound final document URL")
            status = getattr(response, "status", None)
            if type(status) is not int or status != 200:
                raise _http_attachment_failure(
                    status, getattr(response, "headers", None)
                )
            mime = (
                response.headers.get("Content-Type", "")
                if response.headers is not None
                else ""
            )
            content = response.read(limit + 1)
    except AccessFailure:
        raise
    except HTTPError as exc:
        raise _http_attachment_failure(exc.code, exc.headers) from None
    except Exception as exc:  # noqa: BLE001 - finite diagnostic only, never raw exception
        raise _attachment_failure(exception_reason(exc)) from None
    if len(content) > limit:
        raise _attachment_failure(AccessReason.UNVERIFIED_FORMAT, status=200)
    reason = attachment_reason(
        content, mime if isinstance(mime, str) else "", file_name="original.docx"
    )
    if reason is not None:
        raise _attachment_failure(reason, status=200, body=content)
    try:
        validate_docx(content)
    except (ValueError, RuntimeError, OSError):
        raise _attachment_failure(
            AccessReason.UNVERIFIED_FORMAT, status=200, body=content
        ) from None
    if capture is not None:
        capture.observe_verified_direct(final_url=final_url, content=content, observed_at=datetime.now(UTC),
                                        reservation=reservation)
    return content


def record_access_failure(record, callback, *args):
    """Use existing recovery journal; a failure stays unverified and is never retried here."""
    try:
        return callback(*args)
    except AccessFailure as exc:
        try:
            evidence = _safe_access_observation(exc.observation)
        except (ValueError, TypeError, OverflowError):
            raise ValueError("invalid source access evidence") from None
        record("source_access_failure", evidence)
        raise


def _detail_failure(detail):
    raw = detail.raw
    if type(raw) is not dict:
        return
    pairs = [
        (stage, raw[key])
        for stage, key in (
            ("card", "access_failure"),
            ("inventory", "documents_access_failure"),
        )
        if key in raw
    ]
    if not pairs:
        return
    # The current in-process A01 producer owns the observation. Refuse ambiguous
    # or untyped input before allowing it into the existing durable journal.
    if len(pairs) != 1:
        raise ValueError("ambiguous source access evidence")
    stage, obs = pairs[0]
    raise AccessFailure(_safe_access_observation(obs, expected_stage=stage))


def _safe_access_observation(
    obs, *, expected_stage=None, allowed_channels=("public_http",),
    allowed_stages=("card", "inventory", "attachment"),
):
    fields = {
        "schema",
        "reason",
        "channel",
        "stage",
        "observed_at_utc",
        "http_status",
        "body_sha256",
        "retry_not_before_utc",
        "absence_proven",
        "automatic_fallback_allowed",
    }
    if (
        type(obs) is not dict
        or set(obs) != fields
        or type(obs["schema"]) is not int
        or obs["schema"] != 1
        or type(obs["channel"]) is not str
        or obs["channel"] not in allowed_channels
        or type(obs["stage"]) is not str
        or obs["stage"] not in allowed_stages
        or (expected_stage is not None and obs["stage"] != expected_stage)
        or obs["absence_proven"] is not False
        or obs["automatic_fallback_allowed"] is not False
    ):
        raise ValueError("invalid source access evidence")
    reason = obs["reason"]
    status = obs["http_status"]
    digest = obs["body_sha256"]
    if (
        type(reason) is not str
        or reason not in {r.value for r in AccessReason}
        or (
            status is not None and (type(status) is not int or not 100 <= status <= 599)
        )
        or (
            reason in ("http_403", "http_429", "http_503")
            and status != int(reason[-3:])
        )
        or (reason == "http_other" and status in (None, 200, 403, 429, 503))
        or (
            reason in ("tls_error", "timeout", "transport_error") and status is not None
        )
        or (
            status in (403, 429, 503)
            and reason
            not in (f"http_{status}", "anubis_challenge", "captcha_challenge")
        )
        or (
            digest is not None
            and (
                type(digest) is not str or re.fullmatch(r"[0-9a-f]{64}", digest) is None
            )
        )
    ):
        raise ValueError("invalid source access evidence")

    def utc(raw_value):
        if type(raw_value) is not str:
            raise ValueError("invalid source access clock")
        try:
            value = datetime.fromisoformat(raw_value)
        except ValueError:
            raise ValueError("invalid source access clock") from None
        if value.utcoffset() != timedelta(0) or value.isoformat() != raw_value:
            raise ValueError("invalid source access clock")
        return value

    at = utc(obs["observed_at_utc"])
    if (
        obs["retry_not_before_utc"] is not None
        and utc(obs["retry_not_before_utc"]) < at
    ):
        raise ValueError("invalid source access clock")
    return dict(obs)


def _signed_extension(name):
    return next((ext for ext in (".docx", ".xlsx") if name.lower().endswith(ext + ".zip")), None)


def _verified_original_evidence(document, folder):
    if not document.local_path or not document.sha256:
        raise ValueError("missing original evidence")
    path = Path(document.local_path)
    if (
        path.is_symlink()
        or not path.is_file()
        or path.resolve().parent != folder
        or path.stat().st_size > MAX_ENVELOPE
    ):
        raise ValueError("unsafe stored original file")
    with path.open("rb") as stream:
        content = stream.read(MAX_ENVELOPE + 1)
    if len(content) != document.size_bytes or digest(content) != document.sha256:
        raise ValueError("original bytes disagree with registered evidence")
    extension = _signed_extension(document.file_name)
    evidence = None
    if extension:
        member, evidence, _ = unwrap_signed_office(path, document.sha256, extension=extension)
        _validate_office(member, extension)
    else:
        validate_docx(content)
    return path, evidence


def verified_original(document, folder):
    return _verified_original_evidence(document, folder)[0]


def save_original(folder, document, content):
    validate_docx(content)
    if (
        not document.file_name.lower().endswith(".docx")
        or document.local_path
        or document.sha256
    ):
        raise ValueError("not an empty DOCX destination")
    from uuid import UUID

    if str(UUID(str(document.id))) != str(document.id):
        raise ValueError("invalid document identity")
    folder.mkdir(parents=True, exist_ok=True)
    if folder.resolve() != folder or folder.is_symlink():
        raise ValueError("unsafe original directory")
    path = folder / (str(document.id) + ".docx")
    fd = os.open(path, os.O_WRONLY | os.O_CREAT | os.O_EXCL | os.O_NOFOLLOW, 0o600)
    with os.fdopen(fd, "wb") as f:
        f.write(content)
        f.flush()
        os.fsync(f.fileno())
    fd = os.open(folder, os.O_RDONLY | os.O_DIRECTORY)
    try:
        os.fsync(fd)
    finally:
        os.close(fd)
    return path, digest(content)


def source_inventory(tender, detail):
    if (
        tender.source != "eis"
        or tender.law_type != "44fz"
        or detail.registry_number != tender.registry_number
        or detail.law_type != "44fz"
    ):
        raise ValueError("active source revision not proven")
    _detail_failure(detail)
    revision = detail.active_revision
    selection = detail.raw.get("document_revision_selection") or {}
    if (
        tender.source != "eis"
        or tender.law_type != "44fz"
        or detail.registry_number != tender.registry_number
        or detail.law_type != "44fz"
        or detail.network_status != "success"
        or detail.raw.get("documents_fetch_status") != "success"
        or selection.get("status") != "active_revision_selected"
        or selection.get("requires_review") is not False
        or not revision
        or revision.active is not True
        or not isinstance(revision.revision, int)
        or revision.revision <= 0
        or not revision.publication_timestamp
        or not revision.source_url
        or not _official_url(revision.source_url, registry=tender.registry_number)
        or not detail.documents_html
        or detail.document_links != revision.document_links
        or not 1 <= len(detail.document_links) <= 10
    ):
        raise ValueError("active source revision not proven")
    links = []
    for link in detail.document_links:
        name = link.file_name or link.title
        if (
            not name
            or not name.lower().endswith((".docx", ".docx.zip", ".xlsx.zip"))
            or not _official_url(link.url)
        ):
            raise ValueError("unsupported recovery original")
        identity = (str((link.raw or {}).get("uid") or link.url).casefold(), link.url, name)
        if _signed_extension(name):
            stored = [
                doc for doc in tender.documents
                if doc.source_document_id
                and (doc.source_document_id.casefold(), doc.file_url, doc.file_name) == identity
            ]
            if (
                len(stored) != 1 or stored[0].download_status != "downloaded"
                or not stored[0].local_path or not stored[0].sha256
                or type(stored[0].size_bytes) is not int
                or not 0 < stored[0].size_bytes <= MAX_ENVELOPE
            ):
                raise ValueError("signed ZIP recovery requires an existing downloaded original")
        links.append(identity)
    if len({x[0] for x in links}) != len(links):
        raise ValueError("duplicate source attachment ID")
    revision_identity = (
        revision.revision,
        revision.publication_timestamp,
        revision.source_url,
    )
    if tender.documents:
        existing = []
        for doc in tender.documents:
            meta = doc.raw_meta or {}
            r = meta if meta.get("documents_html_sha256") else meta.get("raw") or {}
            if (
                (
                    r.get("revision"),
                    r.get("revision_publication_timestamp"),
                    r.get("revision_source_url"),
                )
                != revision_identity
                or not doc.source_document_id
                or not doc.file_url
            ):
                raise ValueError("stored document revision differs")
            existing.append(
                (doc.source_document_id.casefold(), doc.file_url, doc.file_name)
            )
        if sorted(existing) != sorted(links):
            raise ValueError("stored inventory differs from current source")
    return {"revision": list(revision_identity), "links": sorted(links)}



def _verify_companion_projection(document, evidence, chunks, text):
    """Reject legacy single-member or inconsistent companion projections."""
    raw = document.raw_meta or {}
    if raw.get("signed_zip") != evidence:
        raise ValueError("signed ZIP projection evidence mismatch")
    expected = {
        evidence["member_sha256"]: (
            evidence["member_name"],
            f"tender-document://{document.id}/member/{evidence['member_sha256']}",
        ),
        evidence["pdf_companion"]["member_sha256"]: (
            evidence["pdf_companion"]["member_name"],
            f"tender-document://{document.id}/pdf-companion/{evidence['pdf_companion']['member_sha256']}",
        ),
    }
    receipts = (raw.get("data_platform_processing") or {}).get("metadata", {}).get("signed_office_members")
    if not isinstance(receipts, list) or len(receipts) != 2:
        raise ValueError("signed ZIP member receipts missing")
    indexed = {}
    for receipt in receipts:
        if not isinstance(receipt, dict):
            raise TypeError("signed ZIP member receipt mismatch")
        sha = receipt.get("member_sha256")
        if (
            sha not in expected or sha in indexed
            or (receipt.get("member_name"), receipt.get("canonical_uri")) != expected[sha]
            or any(not isinstance(receipt.get(k), str) or not receipt[k]
                   for k in ("resource_id", "document_id"))
        ):
            raise ValueError("signed ZIP member receipt mismatch")
        indexed[sha] = receipt
    if any(len({r[key] for r in receipts}) != 2 for key in ("resource_id", "document_id")):
        raise ValueError("signed ZIP member receipt collision")
    seen = set()
    for chunk in chunks:
        if (
            type(chunk.char_start) is not int or type(chunk.char_end) is not int
            or not 0 <= chunk.char_start < chunk.char_end <= len(text)
            or text[chunk.char_start:chunk.char_end].strip() != chunk.text
        ):
            raise ValueError("signed ZIP projection span mismatch")
        platform = chunk.raw_meta["data_platform"]
        refs = platform.get("archive_members")
        if not isinstance(refs, list) or not refs:
            raise ValueError("signed ZIP member references missing")
        for ref in refs:
            if not isinstance(ref, dict):
                raise TypeError("signed ZIP member reference mismatch")
            sha = ref.get("member_sha256")
            if (
                sha not in indexed
                or any(ref.get(k) != v for k, v in indexed[sha].items())
                or not isinstance(ref.get("chunk_id"), str) or not ref["chunk_id"]
                or ref.get("coordinate_space") != "normalized_member_text"
                or type(ref.get("char_start")) is not int
                or type(ref.get("char_end")) is not int
                or not 0 <= ref["char_start"] < ref["char_end"]
            ):
                raise ValueError("signed ZIP member reference mismatch")
            seen.add(sha)
        if any(platform.get(k) != refs[0].get(k) for k in ("resource_id", "document_id", "canonical_uri", "chunk_id")):
            raise ValueError("signed ZIP primary projection mismatch")
    if seen != set(expected):
        raise ValueError("signed ZIP member coverage incomplete")


def next_document_stage(repo, tender, folder):
    """Check all persisted originals; pick one deterministic incomplete document."""
    if not tender.documents:
        if repo.count_chunks_by_tender(tender.id):
            raise ValueError("empty inventory with unexpected chunks")
        return "register_inventory", None, []
    evidence = []
    pending = []
    for d in sorted(tender.documents, key=lambda x: str(x.id)):
        chunks = repo.list_document_chunks(d.id)
        if d.download_status != "downloaded":
            if (
                d.download_status not in {"pending", "failed"}
                or chunks
                or d.local_path
                or d.sha256
                or not d.file_name.lower().endswith(".docx")
            ):
                raise ValueError("unexpected pending document state")
            if (folder / (str(d.id) + ".docx")).exists():
                raise ValueError("unreconciled original destination")
            stage = "download_document"
        else:
            original, signed_evidence = _verified_original_evidence(d, folder)
            if d.text_extraction_status == "extracted":
                if not d.extracted_text_path or not chunks:
                    raise ValueError("incomplete extracted document")
                p = Path(d.extracted_text_path)
                if (
                    p.is_symlink()
                    or not p.is_file()
                    or p.resolve().parent != folder.parent / "extracted_text"
                    or p.stat().st_size > 8 * 1024**2
                ):
                    raise ValueError("unsafe extracted document path")
                text = p.read_text(encoding="utf-8")
                if len(text) != d.extracted_text_chars:
                    raise ValueError("extracted text length mismatch")
                raw = d.raw_meta if isinstance(d.raw_meta, dict) else {}
                processing = raw.get("data_platform_processing")
                meta = processing.get("metadata") if isinstance(processing, dict) else None
                review = processing.get("ocr_review") if isinstance(processing, dict) else None
                companion = meta.get("pdf_companion_metadata") if isinstance(meta, dict) else None
                if (not isinstance(review, dict) or review.get("requires_review") is not False
                        or processing_gap(meta) or processing_gap(companion)):
                    raise ValueError("extracted evidence needs review")
                for c in chunks:
                    meta = c.raw_meta or {}
                    if (
                        meta.get("source") != "data_platform_projection"
                        or not meta.get("data_platform", {}).get("chunk_id")
                        or c.document_id != d.id
                        or digest(c.text.encode()) != c.text_hash
                    ):
                        raise ValueError("projection chunk evidence mismatch")
                if signed_evidence is not None and signed_evidence.get("pdf_companion"):
                    _verify_companion_projection(d, signed_evidence, chunks, text)
                stage = "complete"
            else:
                if (
                    chunks
                    or d.extracted_text_path
                    or d.text_extraction_status
                    not in {"pending", "unsupported", "failed"}
                ):
                    raise ValueError("unreconciled projection")
                if (original.parent.parent / "extracted_text" / f"{d.id}.txt").exists():
                    raise ValueError("unreconciled extracted text destination")
                stage = "project_document"
        evidence.append(
            {
                "id": str(d.id),
                "state": stage,
                "original_sha256": d.sha256,
                "chunks": sorted((str(c.id), c.text_hash) for c in chunks),
            }
        )
        if stage != "complete":
            pending.append((stage, d))
    if pending:
        stage, doc = pending[0]
        return stage, doc, evidence
    return "ensure_collection", None, evidence
