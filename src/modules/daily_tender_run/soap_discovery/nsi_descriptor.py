"""Pure validation for one retained NSI descriptor SOAP response.

This module never sends a request or downloads links. A successful descriptor
listing is deliberately not proof of current region codes or law coverage.
"""

import re
from hashlib import sha256
from urllib.parse import urlsplit
from uuid import UUID
from xml.etree import ElementTree as ET

SOAP_NS = "http://schemas.xmlsoap.org/soap/envelope/"
NSI_NS = "http://zakupki.gov.ru/fz44/get-docs-ip/ws"
MAX_RESPONSE_BYTES = 2 * 1024 * 1024


def _name(e):
    return e.tag.rsplit("}", 1)[-1]


def _nsi_field(e):
    return e.tag in {_name(e), f"{{{NSI_NS}}}{_name(e)}"}


def _link(value):
    if (
        not value
        or len(value.encode("utf-8")) > 8192
        or any(ch.isspace() or not ch.isprintable() for ch in value)
    ):
        return False
    u = urlsplit(value)
    host = u.hostname or ""
    return (
        value.startswith("https://")
        and u.scheme == "https"
        and u.username is None
        and u.password is None
        and u.port in (443, None)
        and not u.fragment
        and (host == "zakupki.gov.ru" or host.endswith(".zakupki.gov.ru"))
        and bool(u.path)
    )


def inspect_descriptor(raw: bytes, expected_ref: str) -> dict:
    """Return only safe metadata, no links or raw provider messages.

    A response refId is considered a candidate correlation only when exactly
    equal to our sealed request UUID. If the official schema cannot establish
    its semantics, the caller must not promote this listing to catalog proof.
    """
    result = {
        "schema": "tender.eis-nsi-descriptor-review/1",
        "state": "REVIEW",
        "reason": "INVALID_INPUT",
        "response_sha256": (
            sha256(raw).hexdigest()
            if type(raw) is bytes and len(raw) <= MAX_RESPONSE_BYTES
            else None
        ),
        "link_count": None,
        "request_ref_equal": False,
        "catalog_verified": False,
        "market_complete": False,
        "automatic_get_allowed": False,
    }

    def review(reason):
        return result | {"reason": reason}

    try:
        if (
            type(raw) is not bytes
            or not 0 < len(raw) <= MAX_RESPONSE_BYTES
            or type(expected_ref) is not str
            or str(UUID(expected_ref)) != expected_ref
        ):
            return result
        text = raw.decode("utf-8", "strict")
        if "\x00" in text or "<!DOCTYPE" in text.upper() or "<!ENTITY" in text.upper():
            return review("FORBIDDEN_XML")
        decl = re.match(r"^\ufeff?<\?xml\s+([^?]*)\?>", text)
        if decl:
            encoding = re.search(r"\bencoding\s*=\s*([\'\"])(.*?)\1", decl.group(1))
            if encoding and encoding.group(2).lower() != "utf-8":
                return review("FORBIDDEN_XML")
        root = ET.fromstring(text)
        if root.tag != f"{{{SOAP_NS}}}Envelope":
            return review("INVALID_SOAP_ENVELOPE")
        bodies = [e for e in root if e.tag == f"{{{SOAP_NS}}}Body"]
        if len(bodies) != 1 or [e.tag for e in root] not in (
            [f"{{{SOAP_NS}}}Body"],
            [f"{{{SOAP_NS}}}Header", f"{{{SOAP_NS}}}Body"],
        ):
            return review("INVALID_SOAP_BODY")
        if any(_name(e) == "Fault" for e in root.iter()):
            return review("SOAP_FAULT")
        body = bodies[0]
        rsp = [e for e in root.iter() if _name(e) == "getNsiResponse"]
        if (
            len(rsp) != 1
            or rsp[0].tag != f"{{{NSI_NS}}}getNsiResponse"
            or tuple(body) != (rsp[0],)
            or any(_name(e) == "getNsiRequest" for e in root.iter())
        ):
            return review("RESPONSE_IDENTITY")
        response = rsp[0]
        if any(_name(e) == "errorInfo" for e in root.iter()):
            return review("PROVIDER_ERROR")
        refs = [e for e in response.iter() if _name(e) in {"refId", "refID"}]
        if (
            len(refs) != 1
            or not _nsi_field(refs[0])
            or len(refs[0])
            or refs[0].text != expected_ref
            or refs != [e for e in root.iter() if _name(e) in {"refId", "refID"}]
        ):
            return review("REQUEST_REFERENCE_UNCONFIRMED")
        result["request_ref_equal"] = True
        nd = [e for e in root.iter() if _name(e) == "noData"]
        if nd and (
            len(nd) != 1
            or nd[0] not in list(response.iter())
            or not _nsi_field(nd[0])
            or len(nd[0])
            or nd[0].text != "false"
        ):
            return review("NO_DATA_OR_CONTRADICTION")
        links = [e for e in root.iter() if _name(e) in {"archiveUrl", "archiveURL"}]
        if links != [
            e for e in response.iter() if _name(e) in {"archiveUrl", "archiveURL"}
        ]:
            return review("LINK_SCOPE")
        values = [e.text or "" for e in links]
        if not values:
            return review("NO_DESCRIPTOR_LINKS")
        if len(set(values)) != len(values) or any(
            len(e) or not _nsi_field(e) or not _link(v)
            for e, v in zip(links, values, strict=True)
        ):
            return review("LINK_IDENTITY")
        return result | {
            "state": "DESCRIPTOR_LINKS_OBSERVED",
            "reason": "CATALOG_REMAINS_UNVERIFIED",
            "link_count": len(values),
        }
    except (ET.ParseError, ValueError, TypeError, UnicodeError, OverflowError):
        return review("INVALID_RESPONSE")
