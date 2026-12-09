"""Validate complete UTF-8 XML and retain projection-relevant structure.
Cardinality checks distinguish zero, one, many; two representatives suffice.
Unneeded subtrees are parsed but not retained. Original bytes are hashed.
"""

from __future__ import annotations

import codecs
import hashlib
from xml.etree import ElementTree as ET
from xml.parsers import expat

from src.modules.daily_tender_run.soap_discovery.soap_projection import ProjectionError

CHUNK = 256 * 1024
SCALAR = 16001  # Over-limit witness for existing 16000 character title bound.
LEAF = None
COMMON = dict.fromkeys(
    (
        "purchaseNumber",
        "purchaseObjectInfo",
        "publishDTInEIS",
        "docNumber",
        "docPublishDTInEIS",
    )
)
NOTICE44 = {
    "versionNumber": LEAF,
    "commonInfo": COMMON,
    "notificationInfo": {
        "procedureInfo": {"collectingInfo": {"endDT": LEAF}},
        "contractConditionsInfo": {
            "maxPriceInfo": {"maxPrice": LEAF, "currency": {"code": LEAF}}
        },
    },
    "applicationInfo": {"appNumber": LEAF},
    "cancelReasonInfo": {},
}
DATA223 = dict.fromkeys(
    (
        "registrationNumber",
        "version",
        "name",
        "publicationDateTime",
        "submissionCloseDateTime",
        "status",
    )
)
DATA223["lots"] = {"lot": {"lotData": {"initialSum": LEAF, "currency": {"code": LEAF}}}}
NOTICE223 = {"body": {"item": {"purchaseNoticeData": DATA223}}}
EXPORT = {
    name: NOTICE44
    for name in (
        "epNotificationEF2020",
        "epNotificationEZK2020",
        "epNotificationEOK2020",
        "epNotificationCancel",
        "epNoticeApplicationCancel",
    )
}


class Frame:
    def __init__(self, node, spec):
        self.node = node
        self.spec = spec
        self.counts = {}
        self.text = ""
        self.space = ""
        self.started = False
        self.overflow = False

    def data(self, text):
        if self.spec is not None or len(self.node) or self.overflow:
            return
        if not self.started:
            text = text.lstrip()
            if not text:
                return
            self.started = True
        body = text.rstrip()
        tail = text[len(body) :]
        if not body:
            self.space = (self.space + tail)[:SCALAR]
            return
        combined = self.text + self.space + body
        self.overflow = len(combined) >= SCALAR
        self.text = "x" * SCALAR if self.overflow else combined
        self.space = tail[:SCALAR]


def parse_stream(source, expected_size, progress=lambda: None):
    """Return compact structural witness and SHA of every original byte."""
    stack = []
    root = None
    discard_depth = 0
    parser = expat.ParserCreate(namespace_separator="}")

    def forbidden(*args):
        raise ProjectionError("xml_forbidden")

    def declaration(version, encoding, standalone):
        if encoding is not None and encoding.lower() != "utf-8":
            raise ProjectionError("xml_encoding")

    def start(name, attrs):
        nonlocal root, discard_depth
        if discard_depth:
            discard_depth += 1
            return
        tag = "{" + name if "}" in name else name
        local = name.rsplit("}", 1)[-1]
        if not stack:
            root = ET.Element(tag)
            stack.append(
                Frame(
                    root,
                    EXPORT
                    if local == "export"
                    else NOTICE223
                    if local == "purchaseNotice"
                    else {},
                )
            )
            return
        parent = stack[-1]
        wanted = parent.spec is not None and local in parent.spec
        group = local if wanted else None
        count = parent.counts.get(group, 0)
        if count >= 2:
            discard_depth = 1
            return
        parent.counts[group] = count + 1
        child = ET.SubElement(parent.node, tag)
        if wanted:
            stack.append(Frame(child, parent.spec[local]))
        else:
            discard_depth = 1

    def end(name):
        nonlocal discard_depth
        if discard_depth:
            discard_depth -= 1
            return
        f = stack.pop()
        if f.spec is None:
            f.node.text = f.text

    def data(text):
        if stack and not discard_depth:
            stack[-1].data(text)

    parser.StartElementHandler = start
    parser.EndElementHandler = end
    parser.CharacterDataHandler = data
    parser.StartDoctypeDeclHandler = forbidden
    parser.EntityDeclHandler = forbidden
    parser.ExternalEntityRefHandler = forbidden
    parser.XmlDeclHandler = declaration
    decoder = codecs.getincrementaldecoder("utf-8-sig")("strict")
    h = hashlib.sha256()
    total = 0
    tail = ""
    try:
        while block := source.read(CHUNK):
            total += len(block)
            h.update(block)
            text = decoder.decode(block)
            combined = tail + text.upper()
            if "\x00" in combined or "<!DOCTYPE" in combined or "<!ENTITY" in combined:
                raise ProjectionError("xml_forbidden")
            tail = combined[-10:]
            parser.Parse(text, False)
            progress()
        parser.Parse(decoder.decode(b"", final=True), True)
    except UnicodeError as exc:
        raise ProjectionError("xml_encoding") from exc
    except expat.ExpatError as exc:
        raise ProjectionError("xml_parse") from exc
    if total != expected_size or root is None or stack or discard_depth:
        raise ProjectionError("xml_parse")
    return root, h.hexdigest()
