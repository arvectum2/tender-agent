"""Exact source-bound public EIS integration attachment adapter (opt-in).

No runtime wiring, source admission or current legal-status claim. A trusted
caller must independently admit the raw original notice/plan and exact file IDs
before using a supplied transport. No arbitrary URL or path from chat.
"""

from __future__ import annotations

import hashlib
import io
import json
import os
import re
import stat
import unicodedata
import zipfile
from collections.abc import Callable
from dataclasses import dataclass, field
from datetime import UTC, datetime
from pathlib import Path
from urllib.error import HTTPError, URLError
from urllib.request import Request
from xml.etree import ElementTree as ET

from src.shared.network.http_client import create_urllib_opener

HOST = "https://int.zakupki.gov.ru/eis-integration/filestore/public/file/priz/"
EXPORT_NS = "http://zakupki.gov.ru/oos/export/1"
EP_NS = "http://zakupki.gov.ru/oos/EPtypes/1"
COMMON_NS = "http://zakupki.gov.ru/oos/common/1"
BASE_NS = "http://zakupki.gov.ru/oos/base/1"
NAMESPACES = {
    "http://zakupki.gov.ru/oos/export/1",
    "http://zakupki.gov.ru/oos/EPtypes/1",
    "http://zakupki.gov.ru/oos/base/1",
    "http://zakupki.gov.ru/oos/common/1",
    "http://zakupki.gov.ru/44fz/types/1",
}
NOTICE_TYPES = {
    "epNotificationEF2020",
    "epNotificationEZK2020",
    "epNotificationEOK2020",
}
SUPPORTED = {".doc", ".docx", ".pdf", ".xls", ".xlsx", ".zip", ".xml"}
MAX_XML_BYTES = 2_000_000
MAX_FILE_BYTES = 8_000_000
MAX_TOTAL_BYTES = 20_000_000
MAX_FILES = 40
MAX_EXPANDED_BYTES = 30_000_000
MAX_ARCHIVE_MEMBERS = 1000


class SourceScopeError(ValueError):
    """Invalid/unadmitted original source scope, never a current-state claim."""


def _need(ok):
    if not ok:
        raise SourceScopeError("official integration source scope or format rejected")


def _sha(raw):
    return hashlib.sha256(raw).hexdigest()


def _canonical(obj):
    return json.dumps(
        obj, ensure_ascii=True, sort_keys=True, separators=(",", ":"), allow_nan=False
    ).encode()


def _digest(obj):
    return _sha(_canonical(obj))


def _local(tag):
    return tag.rsplit("}", 1)[-1]


def _ns(tag):
    return tag[1:].split("}", 1)[0] if tag.startswith("{") else ""


def _qname(ns, name):
    return "{" + ns + "}" + name


def _matches(parent, name, ns):
    children = [x for x in parent if _local(x.tag) == name]
    # Reject a same-local shadow in a different otherwise allowed namespace.
    _need(all(x.tag == _qname(ns, name) for x in children))
    return children


def _one(parent, name, ns):
    children = _matches(parent, name, ns)
    _need(len(children) == 1)
    return children[0]


def _text(parent, name, ns):
    child = _one(parent, name, ns)
    value = child.text or ""
    _need(len(child) == 0 and value and value == value.strip())
    return value


def _name_ok(name):
    return (
        isinstance(name, str)
        and 0 < len(name.encode("utf-8")) <= 240
        and name not in (".", "..")
        and not name.startswith(".")
        and "/" not in name
        and chr(92) not in name
        and not any(unicodedata.category(c).startswith("C") for c in name)
    )


def _sha_ok(value):
    return isinstance(value, str) and bool(re.fullmatch(r"[0-9a-f]{64}", value))


@dataclass(frozen=True, slots=True)
class FileRef:
    document_id: str
    original_name: str
    advertised_size: int
    extension: str
    url_sha256: str
    source_locator: str
    eligibility: str
    document_kind_code: str | None
    document_kind_label: str | None
    signature_element_present: bool
    _source_url: str = field(repr=False)

    def metadata(self):
        return {
            "document_id": self.document_id,
            "original_name": self.original_name,
            "advertised_size": self.advertised_size,
            "extension": self.extension,
            "url_sha256": self.url_sha256,
            "source_locator": self.source_locator,
            "eligibility": self.eligibility,
            "document_kind_code": self.document_kind_code,
            "document_kind_label": self.document_kind_label,
            "signature_element_present": self.signature_element_present,
            "signature_verified": False,
        }


@dataclass(frozen=True, slots=True)
class Inventory:
    number: str
    version: int
    notice_sha256: str
    source_revision: str
    files: tuple[FileRef, ...]
    plan_sha256: str

    def metadata(self):
        return {
            "schema": "ta.eis-integration-file-inventory/1",
            "number": self.number,
            "law": "44",
            "notice_version": self.version,
            "notice_sha256": self.notice_sha256,
            "source_revision": self.source_revision,
            "plan_sha256": self.plan_sha256,
            "advertised_count": len(self.files),
            "inventory_complete_for_this_notice": True,
            "current_live_status_verified": False,
            "source_admitted": False,
            "files": [r.metadata() for r in self.files],
        }


def prepare_inventory(
    xml_bytes: bytes, *, number: str, version: int, expected_notice_sha256: str
) -> Inventory:
    """Pure exact notice inventory; no network, filesystem or trust grant."""
    _need(
        type(xml_bytes) is bytes
        and 0 < len(xml_bytes) <= MAX_XML_BYTES
        and _sha_ok(expected_notice_sha256)
        and _sha(xml_bytes) == expected_notice_sha256
        and isinstance(number, str)
        and re.fullmatch(r"[0-9]{19}", number)
        and type(version) is int
        and version > 0
    )
    root = _safe_xml(xml_bytes)
    _need(root.tag == _qname(EXPORT_NS, "export") and len(root) == 1)
    _need(sum(1 for _ in root.iter()) <= 100_000)
    _need(all(_ns(x.tag) in NAMESPACES for x in root.iter()))
    notice = root[0]
    _need(_ns(notice.tag) == EXPORT_NS and _local(notice.tag) in NOTICE_TYPES)
    common = _one(notice, "commonInfo", EP_NS)
    _need(_text(common, "purchaseNumber", EP_NS) == number)
    _need(_text(notice, "versionNumber", EP_NS) == str(version))
    _need(not any(_local(x.tag) == "versionNumber" for x in common))
    attachments = _one(notice, "attachmentsInfo", EP_NS)
    _need(len(attachments) <= MAX_FILES)
    files = []
    seen = set()
    for i, child in enumerate(attachments, 1):
        _need(child.tag == _qname(COMMON_NS, "attachmentInfo"))
        uid = _text(child, "publishedContentId", COMMON_NS)
        name = _text(child, "fileName", COMMON_NS)
        size = _text(child, "fileSize", COMMON_NS)
        url = _text(child, "url", COMMON_NS)
        _need(
            re.fullmatch(r"[0-9A-Fa-f]{32}", uid)
            and uid.casefold() not in seen
            and _name_ok(name)
            and re.fullmatch(r"[0-9]{1,12}", size)
            and url == HOST + uid
        )
        seen.add(uid.casefold())
        size_int = int(size)
        ext = Path(name).suffix.lower()
        eligibility = (
            "ELIGIBLE"
            if ext in SUPPORTED and 0 < size_int <= MAX_FILE_BYTES
            else "REVIEW_FORMAT_OR_SIZE"
        )
        kinds = _matches(child, "docKindInfo", COMMON_NS)
        _need(len(kinds) <= 1)
        code = label = None
        if kinds:
            code = _text(kinds[0], "code", BASE_NS)
            labels = _matches(kinds[0], "name", BASE_NS)
            _need(len(labels) <= 1)
            # A published kind code may have no human label. This is not
            # absence of the UID, original name, size or exact official URL.
            label = _text(kinds[0], "name", BASE_NS) if labels else None
            _need(
                re.fullmatch(r"[A-Za-z0-9_-]{1,32}", code)
                and (label is None or (len(label) <= 300 and not any(
                    unicodedata.category(c).startswith("C") for c in label
                )))
            )
        signatures = _matches(child, "cryptoSigns", COMMON_NS)
        _need(len(signatures) <= 1)
        files.append(
            FileRef(
                uid,
                name,
                size_int,
                ext,
                _sha(url.encode()),
                f"XML:export[1]/{_local(notice.tag)}[1]/attachmentsInfo[1]/attachmentInfo[{i}]",
                eligibility,
                code,
                label,
                bool(signatures),
                url,
            )
        )
    revision = _digest(
        {"number": number, "version": version, "notice_sha256": expected_notice_sha256}
    )
    plan = _digest(
        {"source_revision": revision, "files": [r.metadata() for r in files]}
    )
    return Inventory(
        number, version, expected_notice_sha256, revision, tuple(files), plan
    )


@dataclass(frozen=True, slots=True)
class BinaryResponse:
    status: int
    content_type: str
    payload: bytes
    redirected: bool = False


Transport = Callable[[FileRef], BinaryResponse]


def ordinary_public_binary_transport(ref: FileRef) -> BinaryResponse:
    """Explicitly selected trusted transport; never called by inventory."""
    _need(type(ref) is FileRef and ref.eligibility == "ELIGIBLE")
    _need(re.fullmatch(r"[0-9A-Fa-f]{32}", ref.document_id))
    url = ref._source_url
    _need(url == HOST + ref.document_id)
    _need(
        _sha(url.encode()) == ref.url_sha256
        and 0 < ref.advertised_size <= MAX_FILE_BYTES
    )
    request = Request(
        url,
        method="GET",
        headers={
            "User-Agent": "ArvectumTenderAgent/0.1 read-only",
            "Accept": "*/*",
            "Accept-Encoding": "identity",
            "Connection": "close",
        },
    )
    try:
        opener = create_urllib_opener(
            url, follow_redirects=False, source_direct_connection=True
        )
        with opener.open(request, timeout=15) as response:
            size = response.headers.get("Content-Length")
            if size is not None:
                _need(
                    re.fullmatch(r"[0-9]+", size) and int(size) == ref.advertised_size
                )
            return BinaryResponse(
                response.status,
                response.headers.get("Content-Type", ""),
                response.read(ref.advertised_size + 1),
            )
    except HTTPError as exc:
        code = exc.code
        exc.close()
        return BinaryResponse(code, "", b"", 300 <= code < 400)
    except (URLError, TimeoutError, OSError):
        # No raw response/error/locator leakage.
        return BinaryResponse(0, "", b"")


def _zip_guard(payload: bytes):
    z = zipfile.ZipFile(io.BytesIO(payload))
    try:
        infos = z.infolist()
        names = [i.filename for i in infos]
        _need(
            0 < len(infos) <= MAX_ARCHIVE_MEMBERS
            and len(names)
            == len({unicodedata.normalize("NFC", n).casefold() for n in names})
        )
        _need(sum(i.file_size for i in infos) <= MAX_EXPANDED_BYTES)
        for i in infos:
            p = i.filename
            parts = p.rstrip("/").split("/")
            _need(
                not i.flag_bits & 1
                and p
                and not p.startswith("/")
                and chr(92) not in p
                and ":" not in parts[0]
                and not any(x in ("", ".", "..") for x in parts)
                and not any(unicodedata.category(c).startswith("C") for c in p)
                and not stat.S_ISLNK(i.external_attr >> 16)
            )
        return z
    except BaseException:
        z.close()
        raise


def _safe_xml(raw):
    _need(len(raw) <= MAX_EXPANDED_BYTES)
    # OOXML/official XML parsing only, no external entities/DTD.
    try:
        text = raw.decode("utf-8-sig")
        _need("<!DOCTYPE" not in text.upper() and "<!ENTITY" not in text.upper())
        return ET.fromstring(text)
    except (UnicodeError, ET.ParseError):
        raise SourceScopeError("official XML structure rejected") from None


def _format(payload, extension):
    if extension in (".doc", ".xls"):
        _need(payload.startswith(bytes.fromhex("d0cf11e0a1b11ae1")))
        # OLE alone is not sufficient to distinguish actual Word vs Excel.
        return "OLE_CONTAINER_TYPE_REVIEW_REQUIRED"
    if extension == ".pdf":
        _need(payload.startswith(b"%PDF-") and b"%%EOF" in payload[-2048:])
        return "PDF_BINARY"
    if extension == ".xml":
        _safe_xml(payload)
        return "XML_BINARY"
    _need(extension in (".docx", ".xlsx", ".zip") and payload.startswith(b"PK"))
    with _zip_guard(payload) as z:
        names = set(z.namelist())
        if extension == ".zip":
            # Archive retained intact, no child extraction/complete-packet claim.
            return "ZIP_CHILDREN_REVIEW_REQUIRED"
        _need("[Content_Types].xml" in names)
        _need(not any("vbaproject.bin" in name.lower() for name in names))
        content = z.read("[Content_Types].xml")
        _safe_xml(content)
        if extension == ".docx":
            _need(
                "word/document.xml" in names
                and b"wordprocessingml.document.main+xml" in content
            )
            return "OOXML_WORD"
        _need("xl/workbook.xml" in names and b"spreadsheetml.sheet.main+xml" in content)
        return "OOXML_SPREADSHEET_READER_REQUIRED"


def _write_once(dirfd, name, raw):
    _need(Path(name).name == name and name not in (".", ".."))
    fd = os.open(
        name, os.O_WRONLY | os.O_CREAT | os.O_EXCL | os.O_NOFOLLOW, 0o600, dir_fd=dirfd
    )
    with os.fdopen(fd, "wb") as f:
        f.write(raw)
        f.flush()
        os.fsync(f.fileno())


def acquire_approved(
    xml_bytes: bytes,
    *,
    number: str,
    version: int,
    expected_notice_sha256: str,
    independently_admitted_plan_sha256: str,
    approved_attachment_ids: tuple[str, ...],
    private_stage: Path,
    transport: Transport,
):
    """Explicit trusted local operation, not a public tool/principal factory.

    Caller is responsible for actual owner/source permission and exact plan
    admission. A digest alone is no grant. One reservation, no retry/overwrite.
    Metadata-only result contains no URL, credential, response text or path.
    """
    plan = prepare_inventory(
        xml_bytes,
        number=number,
        version=version,
        expected_notice_sha256=expected_notice_sha256,
    )
    _need(
        _sha_ok(independently_admitted_plan_sha256)
        and independently_admitted_plan_sha256 == plan.plan_sha256
    )
    _need(
        callable(transport)
        and type(approved_attachment_ids) is tuple
        and 0 < len(approved_attachment_ids) <= MAX_FILES
    )
    ids = set(approved_attachment_ids)
    all_ids = {r.document_id for r in plan.files if r.eligibility == "ELIGIBLE"}
    _need(len(ids) == len(approved_attachment_ids) and ids <= all_ids)
    _need(
        sum(r.advertised_size for r in plan.files if r.document_id in ids)
        <= MAX_TOTAL_BYTES
    )
    p = Path(private_stage)
    _need(p.is_absolute() and p.resolve(strict=True) == p)
    fd = os.open(p, os.O_RDONLY | os.O_DIRECTORY | os.O_NOFOLLOW)
    try:
        st = os.fstat(fd)
        lp = p.lstat()
        _need((st.st_dev, st.st_ino) == (lp.st_dev, lp.st_ino))
        _need(
            stat.S_ISDIR(st.st_mode)
            and st.st_uid == os.geteuid()
            and stat.S_IMODE(st.st_mode) == 0o700
        )
        _write_once(
            fd,
            "ATTACHMENT-ATTEMPT.json",
            _canonical(
                {
                    "plan_sha256": plan.plan_sha256,
                    "approved_document_ids": sorted(ids),
                    "state": "ATTEMPT_RESERVED_NO_REPLAY",
                }
            ),
        )
        os.mkdir("originals", mode=0o700, dir_fd=fd)
        ofd = os.open(
            "originals", os.O_RDONLY | os.O_DIRECTORY | os.O_NOFOLLOW, dir_fd=fd
        )
        rows = []
        stopped = False
        try:
            ost = os.fstat(ofd)
            _need(ost.st_uid == os.geteuid() and stat.S_IMODE(ost.st_mode) == 0o700)

            def stage_current():
                path = p.lstat()
                current = os.fstat(fd)
                _need(
                    (path.st_dev, path.st_ino)
                    == (current.st_dev, current.st_ino)
                    == (st.st_dev, st.st_ino)
                )
                _need(
                    stat.S_ISDIR(path.st_mode)
                    and path.st_uid == os.geteuid()
                    and stat.S_IMODE(path.st_mode) == 0o700
                )

            def original_dir_current():
                stage_current()
                now = os.stat("originals", dir_fd=fd, follow_symlinks=False)
                _need((now.st_dev, now.st_ino) == (ost.st_dev, ost.st_ino))
                _need(
                    stat.S_ISDIR(now.st_mode)
                    and now.st_uid == os.geteuid()
                    and stat.S_IMODE(now.st_mode) == 0o700
                )

            original_dir_current()
            for ref in plan.files:
                row = {**ref.metadata(), "disposition": "NOT_ATTEMPTED"}
                if stopped or ref.document_id not in ids:
                    rows.append(row)
                    continue
                try:
                    original_dir_current()
                    response = transport(ref)
                    _need(type(response) is BinaryResponse)
                    _need(
                        type(response.status) is int
                        and (response.status == 0 or 100 <= response.status <= 599)
                        and type(response.redirected) is bool
                    )
                    row["http_status"] = response.status
                    if response.status != 200 or response.redirected:
                        row["disposition"] = "SOURCE_BLOCKED_OR_TRANSPORT_ERROR"
                        stopped = True
                        rows.append(row)
                        continue
                    _need(
                        type(response.content_type) is str
                        and len(response.content_type) <= 256
                    )
                    ct = response.content_type.split(";", 1)[0].strip().lower()
                    _need(
                        ct
                        and (
                            not ct.startswith("text/")
                            or (ref.extension == ".xml" and ct == "text/xml")
                        )
                        and "html" not in ct
                        and "json" not in ct
                    )
                    payload = response.payload
                    _need(
                        type(payload) is bytes and len(payload) == ref.advertised_size
                    )
                    kind = _format(payload, ref.extension)
                    original_dir_current()
                    _write_once(ofd, ref.document_id + ref.extension, payload)
                    original_dir_current()
                    row.update(
                        disposition="SAVED_ORIGINAL",
                        sha256=_sha(payload),
                        actual_size=len(payload),
                        format_state=kind,
                        extraction_state="NOT_EXTRACTED",
                    )
                except Exception:  # noqa: BLE001 - injected source/format/storage boundary; no raw exception string
                    row["disposition"] = "SOURCE_FORMAT_OR_CUSTODY_REVIEW"
                    stopped = True
                rows.append(row)
        finally:
            os.close(ofd)
        result = {
            **plan.metadata(),
            "schema": "ta.eis-integration-originals/1",
            "files": rows,
            "saved_count": sum(r["disposition"] == "SAVED_ORIGINAL" for r in rows),
            "all_advertised_originals_complete": all(
                r["disposition"] == "SAVED_ORIGINAL" for r in rows
            ),
            "required_packet_complete": False,
            "current_live_status_verified": False,
            "automatic_analysis": False,
            "observed_at_utc": datetime.now(UTC).isoformat(),
        }
        original_dir_current()
        _write_once(fd, "ATTACHMENT-RESULT.json", _canonical(result))
        return result
    finally:
        os.close(fd)


def extract_docx_blocks(
    raw: bytes,
    *,
    expected_original_sha256: str,
    max_blocks: int = 200,
    max_total_chars: int = 40_000,
):
    """Bounded local Word XML projection; no file, subprocess, network or macros.

    Stable literal paragraph locators (including table cells) and original byte
    digest. Truncation/unsupported parts remain explicit; not legal/source
    admission or full-document semantic completeness.
    """
    _need(
        type(raw) is bytes
        and 0 < len(raw) <= MAX_FILE_BYTES
        and _sha_ok(expected_original_sha256)
        and _sha(raw) == expected_original_sha256
        and type(max_blocks) is int
        and 1 <= max_blocks <= 500
        and type(max_total_chars) is int
        and 1 <= max_total_chars <= 100_000
    )
    _need(_format(raw, ".docx") == "OOXML_WORD")
    namespace = "{http://schemas.openxmlformats.org/wordprocessingml/2006/main}"
    blocks = []
    count = 0
    chars = 0
    truncated = False
    with _zip_guard(raw) as z:
        names = set(z.namelist())
        selected = sorted(
            n
            for n in names
            if n in ("word/document.xml", "word/footnotes.xml", "word/endnotes.xml")
            or re.fullmatch(r"word/(?:header|footer)[0-9]+\.xml", n)
        )
        # Embedded media/comments/tracked changes/other content not silently
        # promoted into full extraction. Paragraph blocks only.
        omitted_parts = sorted(
            n
            for n in names
            if n.startswith(("word/media/", "word/embeddings/", "word/comments"))
        )
        for member in selected:
            node = _safe_xml(z.read(member))
            for index, paragraph in enumerate(node.iter(namespace + "p"), 1):
                # A nested textbox paragraph is its own occurrence; avoid
                # parent duplication by walking only non-nested paragraphs.
                words = []
                pending = list(reversed(list(paragraph)))
                while pending:
                    child = pending.pop()
                    if child.tag == namespace + "p":
                        continue
                    if child.tag == namespace + "t":
                        words.append(child.text or "")
                    elif child.tag == namespace + "tab":
                        words.append("\t")
                    elif child.tag == namespace + "br":
                        words.append("\n")
                    else:
                        pending.extend(reversed(list(child)))
                value = "".join(words).strip()
                if not value:
                    continue
                count += 1
                if (
                    truncated
                    or len(blocks) >= max_blocks
                    or chars + len(value) > max_total_chars
                ):
                    truncated = True
                    continue
                chars += len(value)
                blocks.append(
                    {
                        "locator": f"{member}:paragraph[{index}]",
                        "literal": value,
                        "artifact_sha256": expected_original_sha256,
                    }
                )
    return {
        "schema": "ta.original-document-local-blocks/1",
        "artifact_sha256": expected_original_sha256,
        "blocks": blocks,
        "nonempty_paragraph_count": count,
        "truncated": truncated,
        "unextracted_embedded_or_comment_part_count": len(omitted_parts),
        "paragraph_projection_complete": not truncated,
        "semantic_extraction_complete": False,
        "current_live_status_verified": False,
    }
