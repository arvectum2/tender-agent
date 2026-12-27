"""Offline bounded SOAP notice projection. No network, database or live status claims.

Supported notice shapes: PRIZ EF/EZK/EOK 2020 and RI223 purchaseNotice.
A caller must supply independently verified source receipts and coverage scope.
"""

from __future__ import annotations

import hashlib
import io
import re
import stat
import zipfile
from collections.abc import Callable
from dataclasses import dataclass
from datetime import UTC, datetime
from decimal import Decimal, InvalidOperation
from itertools import pairwise
from pathlib import PurePosixPath
from typing import TypeVar
from xml.etree import ElementTree as ET

# Deliberately smaller pilot limits than the existing MI collector.
MAX_ZIP = 8 * 1024 * 1024
MAX_XML = 4 * 1024 * 1024
MAX_TOTAL = 64 * 1024 * 1024
MAX_MEMBERS = 256
NS44 = "http://zakupki.gov.ru/oos/export/1"
NS223 = "http://zakupki.gov.ru/223fz/purchase/1"
EP = "http://zakupki.gov.ru/oos/EPtypes/1"
BASE44 = "http://zakupki.gov.ru/oos/base/1"
TYPES223 = "http://zakupki.gov.ru/223fz/types/1"
COMPETITIVE44 = (
    "epNotificationEF2020",
    "epNotificationEZK2020",
    "epNotificationEOK2020",
)


class ProjectionError(ValueError):
    """Stable diagnostics only; never include source XML or credentials."""


@dataclass(frozen=True)
class Notice:
    law: str
    registry: str
    version: int
    title: str
    published_raw: str
    published_utc: datetime | None
    deadline_raw: str | None
    deadline_utc: datetime | None
    price_rub: Decimal | None
    archive_sha256: str
    member: str
    xml_sha256: str
    source_status: str | None = None
    current_status: str = "UNKNOWN"
    document_type: str = ""
    buyer: str | None = None
    purchase_method: str | None = None
    publication_clock_id: str | None = None


def digest(raw: bytes) -> str:
    return hashlib.sha256(raw).hexdigest()


def one(
    node: ET.Element, name: str, ns: str, *, optional: bool = False
) -> ET.Element | None:
    # A same-local-name field from another namespace is ambiguous, not evidence.
    matches = [x for x in node if x.tag.rsplit("}", 1)[-1] == name]
    if not matches and optional:
        return None
    if len(matches) != 1 or matches[0].tag != f"{{{ns}}}{name}":
        raise ProjectionError("ambiguous_or_missing_field")
    return matches[0]


def path(node: ET.Element, ns: str, *names: str) -> ET.Element:
    for name in names:
        child = one(node, name, ns)
        assert child is not None
        node = child
    return node


def value(
    node: ET.Element, ns: str, name: str, *, optional: bool = False
) -> str | None:
    child = one(node, name, ns, optional=optional)
    if child is None:
        return None
    if len(child) or not child.text or not child.text.strip():
        if optional and not len(child):
            return None
        raise ProjectionError("invalid_scalar")
    return child.text.strip()


def aware(raw: str | None) -> datetime | None:
    if raw is None:
        return None
    try:
        d = datetime.fromisoformat(raw)
        return d.astimezone(UTC) if "T" in raw and d.utcoffset() is not None else None
    except (ValueError, OverflowError):
        return None


def price(raw: str | None, currency: str | None) -> Decimal | None:
    if currency not in {"RUB", "643"} or raw is None:
        return None
    if len(raw) > 40 or not re.fullmatch(r"[0-9]+(?:\.[0-9]+)?", raw):
        return None
    try:
        n = Decimal(raw)
        return n if n.is_finite() and 0 <= n <= Decimal("1e15") else None
    except InvalidOperation:
        return None


def document_for(law: str, document_type: str | None = None) -> str:
    allowed = (
        COMPETITIVE44
        if law == "44fz"
        else ("purchaseNotice",)
        if law == "223fz"
        else ()
    )
    if not allowed or (document_type is not None and document_type not in allowed):
        raise ProjectionError("unsupported_document_type")
    return allowed[0] if document_type is None else document_type


def parse_xml(raw: bytes) -> ET.Element:
    if type(raw) is not bytes:
        raise ProjectionError("xml_type")
    if len(raw) > MAX_XML:
        raise ProjectionError("xml_size")
    # Reject all non-UTF8 encodings; declarations cannot bypass the DTD guard.
    try:
        text = raw.decode("utf-8-sig", errors="strict")
    except UnicodeError as exc:
        raise ProjectionError("xml_encoding") from exc
    if "\x00" in text or "<!DOCTYPE" in text.upper() or "<!ENTITY" in text.upper():
        raise ProjectionError("xml_forbidden")
    if re.match(
        r"^\s*<\?xml[^?]*encoding\s*=\s*[\"\'](?!utf-8[\"\'])", text, re.IGNORECASE
    ):
        raise ProjectionError("xml_encoding")
    try:
        root = ET.fromstring(text)
    except ET.ParseError as exc:
        raise ProjectionError("xml_parse") from exc
    return root


def project(
    raw: bytes,
    law: str,
    archive_hash: str,
    member: str,
    document_type: str | None = None,
) -> Notice:
    return project_tree(
        parse_xml(raw), digest(raw), law, archive_hash, member, document_type
    )


def published_buyer(notice: ET.Element, law: str) -> str | None:
    """Return a single published buyer, never the responsible organizer."""
    try:
        if law == "44fz":
            info = path(notice, EP, "notificationInfo", "customerRequirementsInfo")
            local = "customerRequirementInfo"
            entries = [x for x in info if x.tag.rsplit("}", 1)[-1] == local]
            if not entries or any(x.tag != f"{{{EP}}}{local}" for x in entries):
                return None
            names = {
                value(path(x, EP, "customer"), BASE44, "fullName", optional=True)
                for x in entries
            }
            if len(names) != 1:
                return None
            name = names.pop()
        else:
            customer = path(notice, NS223, "customer")
            name = value(path(customer, TYPES223, "mainInfo"), TYPES223, "fullName")
        if not name or len(name) > 512 or not name.isprintable():
            return None
        return name
    except ProjectionError:
        # Incomplete buyer metadata does not invalidate the rest of the notice.
        return None


def declared_buyer_clock_223(notice: ET.Element) -> str | None:
    """Bind opaque local clock equality, not a UTC offset or a legal event."""
    try:
        org = path(path(notice, NS223, "customer"), TYPES223, "mainInfo")
        inn = value(org, TYPES223, "inn", optional=True)
        tz = path(org, TYPES223, "timeZone")
        off = value(tz, TYPES223, "offset", optional=True)
        label = value(tz, TYPES223, "name", optional=True)
        if (
            not inn
            or re.fullmatch(r"(?:[0-9]{10}|[0-9]{12})", inn) is None
            or not off
            or re.fullmatch(r"(?:0|-?[1-9]|1[0-4]|-1[0-2])", off) is None
            or not label
            or len(label) > 256
            or not label.isprintable()
        ):
            return None
        # No raw buyer identifier leaves the source parser; a domain-separated
        # fingerprint makes change of party or declared clock fail closed.
        return digest(
            f"soap-ri223-customer-clock-v1\x00{inn}\x00{off}\x00{label}".encode()
        )
    except ProjectionError:
        return None


def project_tree(root, xml_sha, law, archive_hash, member, document_type=None):
    expected_type = document_for(law, document_type)
    if law == "44fz":
        ns = NS44
        if root.tag != f"{{{ns}}}export" or len(root) != 1:
            raise ProjectionError("unsupported_document")
        n = path(root, ns, expected_type)
        ns = EP
        c = path(n, ns, "commonInfo")
        number = value(c, ns, "purchaseNumber")
        version = value(n, ns, "versionNumber")
        title = value(c, ns, "purchaseObjectInfo")
        published = value(c, ns, "publishDTInEIS")
        info = path(n, ns, "notificationInfo")
        deadline = value(path(info, ns, "procedureInfo", "collectingInfo"), ns, "endDT")
        conditions = one(info, "contractConditionsInfo", ns, optional=True)
        p = (
            one(conditions, "maxPriceInfo", ns, optional=True)
            if conditions is not None
            else None
        )
        currency = one(p, "currency", ns, optional=True) if p is not None else None
        amount = price(
            value(p, ns, "maxPrice", optional=True) if p is not None else None,
            value(currency, BASE44, "code", optional=True)
            if currency is not None
            else None,
        )
        buyer = published_buyer(n, law)
        buyer_clock = None
        method = None
        status = None
        digits = 19
    elif law == "223fz":
        ns = NS223
        if root.tag != f"{{{ns}}}purchaseNotice":
            raise ProjectionError("unsupported_document")
        c = path(root, ns, "body", "item", "purchaseNoticeData")
        number = value(c, ns, "registrationNumber")
        version = value(c, ns, "version")
        title = value(c, ns, "name")
        published = value(c, ns, "publicationDateTime")
        deadline = value(c, ns, "submissionCloseDateTime", optional=True)
        status = value(c, ns, "status", optional=True)
        lots = one(c, "lots", ns, optional=True)
        amount = None
        if lots is not None and len(lots) == 1:
            ns = TYPES223
            lot = path(lots, ns, "lot", "lotData")
            currency = one(lot, "currency", ns, optional=True)
            amount = price(
                value(lot, ns, "initialSum", optional=True),
                value(currency, ns, "code", optional=True)
                if currency is not None
                else None,
            )
        buyer = published_buyer(c, law)
        buyer_clock = declared_buyer_clock_223(c)
        try:
            method = value(c, NS223, "purchaseCodeName", optional=True)
        except ProjectionError:
            method = None
        if method and (len(method) > 512 or not method.isprintable()):
            method = None
        digits = 11
    else:
        raise ProjectionError("unsupported_law")
    if not number or not re.fullmatch(rf"[0-9]{{{digits}}}", number):
        raise ProjectionError("registry_identity")
    if not version or not re.fullmatch(r"[1-9][0-9]{0,5}", version):
        raise ProjectionError("revision_identity")
    assert title and published
    if (
        len(title) > 16000
        or len(published) > 64
        or (deadline is not None and len(deadline) > 64)
        or (status and len(status) > 64)
    ):
        raise ProjectionError("scalar_size")
    return Notice(
        law,
        number,
        int(version),
        title,
        published,
        aware(published),
        deadline,
        aware(deadline),
        amount,
        archive_hash,
        member,
        xml_sha,
        status,
        document_type=expected_type,
        buyer=buyer,
        purchase_method=method,
        publication_clock_id=buyer_clock,
    )


def scan(
    raw: bytes, expected_sha: str, law: str, document_type: str | None = None
) -> tuple[Notice, ...]:
    expected_type = document_for(law, document_type)
    return scan_documents(
        raw,
        expected_sha,
        lambda b, h, member: project(b, law, h, member, expected_type),
    )


T = TypeVar("T")


def scan_documents(
    raw: bytes, expected_sha: str, projector: Callable[[bytes, str, str], T]
) -> tuple[T, ...]:
    return tuple(iter_scan_documents(raw, expected_sha, projector))


def iter_scan_documents(raw, expected_sha, projector, *, full=False):
    if type(raw) is not bytes or len(raw) > MAX_ZIP:
        raise ProjectionError("archive_size")
    if not re.fullmatch(r"[a-f0-9]{64}", expected_sha) or digest(raw) != expected_sha:
        raise ProjectionError("archive_identity")
    yield from iter_zip_documents(io.BytesIO(raw), expected_sha, projector, full=full)


def iter_zip_documents(
    file,
    expected_sha,
    projector,
    *,
    full=False,
    progress=lambda: None,
    on_reject=None,
    stream_projector=None,
):
    """Caller verifies file hash; full mode streams each member independently."""
    try:
        with zipfile.ZipFile(file) as z:
            members = z.infolist()
            if (
                not members
                or (not full and len(members) > MAX_MEMBERS)
                or (not full and sum(m.file_size for m in members) > MAX_TOTAL)
            ):
                raise ProjectionError("archive_budget")
            seen = set()
            found = False
            for ordinal, m in enumerate(members, 1):
                p = PurePosixPath(m.filename)
                mode = m.external_attr >> 16
                if (
                    p.is_absolute()
                    or ".." in p.parts
                    or "\\" in m.filename
                    or ":" in m.filename
                    or not p.parts
                    or m.filename in seen
                    or len(m.filename) > 512
                    or any(ord(ch) < 32 for ch in m.filename)
                    or stat.S_IFMT(mode) not in (0, stat.S_IFREG, stat.S_IFDIR)
                    or m.flag_bits & 1
                ):
                    raise ProjectionError("unsafe_member")
                seen.add(m.filename)
                if m.is_dir():
                    continue
                try:
                    if p.suffix.lower() != ".xml":
                        raise ProjectionError("unsupported_member")
                    if m.compress_type not in (
                        zipfile.ZIP_STORED,
                        zipfile.ZIP_DEFLATED,
                    ):
                        raise ProjectionError("unsupported_compression")
                    if m.file_size > MAX_XML and stream_projector is None:
                        raise ProjectionError("xml_size")
                    try:
                        with z.open(m) as fh:
                            if m.file_size > MAX_XML:
                                row = stream_projector(
                                    fh, m.file_size, expected_sha, m.filename
                                )
                            else:
                                b = fh.read(MAX_XML + 1)
                                if len(b) != m.file_size or len(b) > MAX_XML:
                                    raise ProjectionError("xml_size")
                                row = projector(b, expected_sha, m.filename)
                    except zipfile.BadZipFile as exc:
                        # Only the isolated CRC failure is recoverable. Broken
                        # ZIP structure, overlapping records etc. remain fatal.
                        if (
                            not full
                            or on_reject is None
                            or not str(exc).startswith("Bad CRC-32 for file ")
                        ):
                            raise
                        raise ProjectionError("member_crc") from None
                except ProjectionError as exc:
                    if not full or on_reject is None:
                        raise
                    # Only fixed categories, never exception strings or member names.
                    reason = exc.args[0] if len(exc.args) == 1 else None
                    category = (
                        {
                            "unsupported_member": "UNSUPPORTED_MEMBER",
                            "unsupported_compression": "UNSUPPORTED_COMPRESSION",
                            "xml_size": "XML_SIZE",
                            "member_crc": "MEMBER_CRC",
                            "xml_parse": "XML_PARSE",
                            "xml_encoding": "XML_ENCODING",
                            "xml_forbidden": "XML_FORBIDDEN",
                        }.get(reason, "XML_PROJECTION_REVIEW")
                        if type(reason) is str
                        else "XML_PROJECTION_REVIEW"
                    )
                    on_reject(
                        {
                            "archive_sha256": expected_sha,
                            "member_index": ordinal,
                            "member_sha256": digest(
                                m.filename.encode("utf-8", errors="surrogatepass")
                            ),
                            "reason": category,
                        }
                    )
                else:
                    yield row
                found = True
                progress()
            if not found:
                raise ProjectionError("no_notices")
    except (
        zipfile.BadZipFile,
        OSError,
        RuntimeError,
        NotImplementedError,
        EOFError,
    ) as exc:
        raise ProjectionError("archive_unreadable") from exc


_NAIVE_ISO = re.compile(
    r"[0-9]{4}-[0-9]{2}-[0-9]{2}T[0-9]{2}:[0-9]{2}:[0-9]{2}(?:\.[0-9]{1,6})?"
)


def publication_precedes(a: Notice, b: Notice) -> bool:
    if a.published_utc is not None and b.published_utc is not None:
        return a.published_utc < b.published_utc
    if (
        a.law != "223fz"
        or b.law != "223fz"
        or a.published_utc is not None
        or b.published_utc is not None
        or a.buyer is None
        or a.buyer != b.buyer
        or a.publication_clock_id is None
        or a.publication_clock_id != b.publication_clock_id
        or _NAIVE_ISO.fullmatch(a.published_raw) is None
        or _NAIVE_ISO.fullmatch(b.published_raw) is None
    ):
        return False
    try:
        # Relative comparison of two timestamps on the same observed declared
        # local clock. Their absolute UTC publication times remain unknown.
        return datetime.fromisoformat(a.published_raw) < datetime.fromisoformat(
            b.published_raw
        )
    except (ValueError, OverflowError):
        return False


def latest_observed(rows: tuple[Notice, ...]) -> tuple[Notice, ...]:
    """Dedup identical bytes, reject conflicting editions and contradictory chronology."""
    grouped: dict[tuple[str, str], dict[int, Notice]] = {}
    for row in rows:
        versions = grouped.setdefault((row.law, row.registry), {})
        prior = versions.get(row.version)
        if prior is not None and prior.xml_sha256 != row.xml_sha256:
            raise ProjectionError("revision_conflict")
        if prior is None or (row.archive_sha256, row.member) < (
            prior.archive_sha256,
            prior.member,
        ):
            versions[row.version] = row
    selected = []
    for _, versions in sorted(grouped.items()):
        ordered = [versions[v] for v in sorted(versions)]
        if len({n.document_type for n in ordered}) != 1:
            raise ProjectionError("procedure_type_conflict")
        for a, b in pairwise(ordered):
            if not publication_precedes(a, b):
                raise ProjectionError("revision_chronology_unknown")
        selected.append(ordered[-1])
    return tuple(selected)
