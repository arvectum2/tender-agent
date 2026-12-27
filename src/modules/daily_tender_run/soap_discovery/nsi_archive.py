"""Private offline NSI descriptor ZIP inspection, not a region catalog."""

import io
import re
import stat
import zipfile
from hashlib import sha256
from xml.etree import ElementTree as ET

from src.modules.daily_tender_run.soap_discovery.nsi_descriptor import (
    NSI_NS,
    inspect_descriptor,
)
from src.modules.daily_tender_run.soap_discovery.soap_projection import MAX_XML, MAX_ZIP

NAME = re.compile(r"nsiAllList_all_[0-9]{14}_[0-9]+\.xml\.zip")
CODE = re.compile(r"[A-Za-z][A-Za-z0-9_]{1,127}")
REGION = re.compile(
    r"регион|субъект.{0,35}(?:российск|рф)|территориал|кладр", re.IGNORECASE
)


def digest(raw):
    return sha256(raw).hexdigest()


def local(n):
    return n.tag.rsplit("}", 1)[-1]


def allowed(n):
    return n.tag in {local(n), f"{{{NSI_NS}}}{local(n)}"}


def descriptor_link(raw, request_id, expected_link_hash, expected_name):
    """Return exact private signed URL, never log it."""
    proof = inspect_descriptor(raw, request_id)
    if proof["state"] != "DESCRIPTOR_LINKS_OBSERVED" or proof["link_count"] != 1:
        raise ValueError("descriptor listing")
    root = ET.fromstring(raw)
    groups = [n for n in root.iter() if local(n) == "nsiArchiveInfo"]
    if len(groups) != 1 or not allowed(groups[0]):
        raise ValueError("descriptor archive identity")
    group = groups[0]
    if local(group) != "nsiArchiveInfo":
        raise ValueError("descriptor archive group")
    links = [n for n in group if local(n) in {"archiveUrl", "archiveURL"}]
    names = [n for n in group if local(n) == "archiveName"]
    if (
        len(links) != 1
        or len(names) != 1
        or any(not allowed(n) or len(n) for n in (*links, *names))
        or [n for n in root.iter() if local(n) == "archiveName"] != names
        or [n for n in root.iter() if local(n) in {"archiveUrl", "archiveURL"}] != links
        or type(expected_name) is not str
        or NAME.fullmatch(expected_name) is None
        or names[0].text != expected_name
        or digest((links[0].text or "").encode()) != expected_link_hash
    ):
        raise ValueError("descriptor name/link pin")
    return links[0].text


def inspect_archive(raw, expected_name):
    """Strict expected single descriptor XML member, no extraction or new source call."""
    if (
        type(raw) is not bytes
        or not 0 < len(raw) <= MAX_ZIP
        or not NAME.fullmatch(expected_name)
    ):
        raise ValueError("descriptor ZIP bounds")
    with zipfile.ZipFile(io.BytesIO(raw)) as z:
        members = z.infolist()
        if len(members) != 1:
            raise ValueError("descriptor member denominator")
        m = members[0]
        unix_type = stat.S_IFMT(m.external_attr >> 16)
        if (
            m.filename != expected_name[:-4]
            or m.is_dir()
            or unix_type not in (0, stat.S_IFREG)
            or m.flag_bits & 1
            or m.compress_type not in (zipfile.ZIP_STORED, zipfile.ZIP_DEFLATED)
            or not 0 < m.file_size <= MAX_XML
            or m.compress_size > MAX_ZIP
        ):
            raise ValueError("descriptor member custody")
        with z.open(m) as f:
            xml = f.read(MAX_XML + 1)
        if len(xml) != m.file_size:
            raise ValueError("descriptor XML size")
    text = xml.decode("utf-8", "strict")
    if "\x00" in text or "<!DOCTYPE" in text.upper() or "<!ENTITY" in text.upper():
        raise ValueError("descriptor XML forbidden")
    decl = re.match(r"^\ufeff?<\?xml\s+([^?]*)\?>", text)
    if decl:
        encoding = re.search(r"\bencoding\s*=\s*(['\"])(.*?)\1", decl.group(1))
        if encoding and encoding.group(2).lower() != "utf-8":
            raise ValueError("descriptor XML encoding")
    root = ET.fromstring(text)
    # Candidate descriptor codes only. No claim of semantics until the
    # authentic schema/descriptor definition is reviewed separately.
    candidate = set()
    code_tags = {"code", "nsiCode", "nsiCode44", "nsiType"}
    title_tags = {"name", "nsiName", "title", "description"}
    for n in root.iter():
        codes = {
            c.text
            for c in n
            if local(c) in code_tags
            and len(c) == 0
            and c.text
            and CODE.fullmatch(c.text)
        }
        titles = [
            c.text for c in n if local(c) in title_tags and len(c) == 0 and c.text
        ]
        if len(codes) == 1 and any(REGION.search(t) for t in titles):
            candidate.update(codes)
    return {
        "schema": "tender.eis-nsi-descriptor-archive-review/1",
        "state": "DESCRIPTOR_XML_OBSERVED",
        "archive_sha256": digest(raw),
        "xml_sha256": digest(xml),
        "root_local_name": local(root)
        if re.fullmatch(r"[A-Za-z_][A-Za-z0-9_.-]{0,127}", local(root))
        else None,
        "xml_elements": sum(1 for _ in root.iter()),
        "candidate_descriptor_code_count": len(candidate),
        "candidate_descriptor_codes": sorted(candidate)
        if len(candidate) <= 25
        else None,
        "catalog_verified": False,
        "market_complete": False,
        "automatic_get_allowed": False,
    }
