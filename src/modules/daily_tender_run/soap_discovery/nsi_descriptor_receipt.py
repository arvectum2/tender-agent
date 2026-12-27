"""Pure, one-descriptor intent and response metadata binding. No network.

A caller must retain intent bytes before dispatch and raw response privately.
This contract does not attest a live request was sent or prove user approval.
"""

import json
import re
from datetime import UTC, datetime
from hashlib import sha256
from uuid import UUID
from xml.etree import ElementTree as ET

from src.modules.daily_tender_run.soap_discovery.nsi_descriptor import (
    MAX_RESPONSE_BYTES,
    NSI_NS,
    SOAP_NS,
    inspect_descriptor,
)

ENDPOINT = "https://int.zakupki.gov.ru/eis-integration/services/getDocsIP"
INTENT_SCHEMA = "tender.eis-nsi-descriptor-intent/1"
RECEIPT_SCHEMA = "tender.eis-nsi-descriptor-receipt/1"
SELECTION = {"nsiCode44": "nsiAllList", "nsiKind": "all"}
SHA = re.compile(r"[0-9a-f]{64}")
MAX_INTENT_BYTES = 4096
MAX_REQUEST_BYTES = 64 * 1024


def canonical(obj):
    return (json.dumps(obj, sort_keys=True, separators=(",", ":")) + "\n").encode()


def _stamp(raw):
    if type(raw) is not str:
        raise ValueError("clock")
    value = datetime.fromisoformat(raw)
    if value.utcoffset() != UTC.utcoffset(value) or raw != value.isoformat():
        raise ValueError("clock")
    return value


def _uuid(value):
    if type(value) is not str or str(UUID(value)) != value:
        raise ValueError("request UUID")
    return value


def _text_children(node, names):
    if (
        [ch.tag for ch in node] != names
        or any(ch.attrib or len(ch) or ch.text is None for ch in node)
        or node.attrib
    ):
        raise ValueError("request structure")
    return {ch.tag: ch.text for ch in node}


def make_intent(request_xml, *, endpoint, sealed_at_utc):
    """Check exact current template fields and hash secret-bearing bytes.

    The raw request is never returned or persisted by this function.
    """
    if (
        type(request_xml) is not bytes
        or not 0 < len(request_xml) <= MAX_REQUEST_BYTES
        or endpoint != ENDPOINT
    ):
        raise ValueError("request boundary")
    text = request_xml.decode("utf-8", "strict")
    if "\x00" in text or "<!DOCTYPE" in text.upper() or "<!ENTITY" in text.upper():
        raise ValueError("request XML")
    # Match the actual template's UTF-8 declaration, without accepting
    # a contradictory declared encoding in otherwise ASCII bytes.
    if not text.startswith('<?xml version="1.0" encoding="UTF-8"?>'):
        raise ValueError("request encoding")
    root = ET.fromstring(text)
    if any(
        node.attrib
        or (len(node) and node.text and node.text.strip())
        or (node.tail and node.tail.strip())
        for node in root.iter()
    ):
        raise ValueError("request mixed content or attributes")
    if root.tag != f"{{{SOAP_NS}}}Envelope" or [e.tag for e in root] != [
        f"{{{SOAP_NS}}}Header",
        f"{{{SOAP_NS}}}Body",
    ]:
        raise ValueError("request envelope")
    header, body = root
    token_header = _text_children(header, ["individualPerson_token"])
    if not token_header["individualPerson_token"].strip():
        raise ValueError("request credential absent")
    if len(body) != 1 or body[0].tag != f"{{{NSI_NS}}}getNsiRequest":
        raise ValueError("request operation")
    request = body[0]
    if request.attrib or [e.tag for e in request] != ["index", "selectionParams"]:
        raise ValueError("request fields")
    index, selection = request
    fields = _text_children(index, ["id", "createDateTime", "mode"])
    if (
        fields["mode"] != "PROD"
        or _text_children(selection, ["nsiCode44", "nsiKind"]) != SELECTION
    ):
        raise ValueError("request selection")
    rid = _uuid(fields["id"])
    if _stamp(fields["createDateTime"]) > _stamp(sealed_at_utc):
        raise ValueError("request chronology")
    return canonical(
        {
            "schema": INTENT_SCHEMA,
            "endpoint": ENDPOINT,
            "method": "getNsiRequest",
            "selection": SELECTION,
            "request_id": rid,
            "request_created_utc": fields["createDateTime"],
            "sealed_at_utc": sealed_at_utc,
            "request_sha256": sha256(request_xml).hexdigest(),
            "post_cap": 1,
            "archive_get_cap": 0,
            "retry_cap": 0,
        }
    )


def review_receipt(
    intent_raw,
    expected_intent_sha256,
    response_raw,
    *,
    observed_at_utc,
    endpoint,
    http_status,
    evidence_kind,
):
    """Bind immutable intent and capture metadata without claiming attestation."""
    if (
        type(intent_raw) is not bytes
        or not 0 < len(intent_raw) <= MAX_INTENT_BYTES
        or type(expected_intent_sha256) is not str
        or SHA.fullmatch(expected_intent_sha256) is None
        or sha256(intent_raw).hexdigest() != expected_intent_sha256
        or endpoint != ENDPOINT
        or type(http_status) is not int
        or not 100 <= http_status <= 599
        or evidence_kind not in {"SYNTHETIC_OFFLINE", "RETAINED_UNATTESTED"}
    ):
        raise ValueError("receipt boundary")
    obj = json.loads(intent_raw)
    fields = {
        "schema",
        "endpoint",
        "method",
        "selection",
        "request_id",
        "request_created_utc",
        "sealed_at_utc",
        "request_sha256",
        "post_cap",
        "archive_get_cap",
        "retry_cap",
    }
    if (
        type(obj) is not dict
        or set(obj) != fields
        or canonical(obj) != intent_raw
        or obj["schema"] != INTENT_SCHEMA
        or obj["endpoint"] != ENDPOINT
        or obj["method"] != "getNsiRequest"
        or obj["selection"] != SELECTION
        or any(
            type(obj[k]) is not int
            for k in ("post_cap", "archive_get_cap", "retry_cap")
        )
        or (obj["post_cap"], obj["archive_get_cap"], obj["retry_cap"]) != (1, 0, 0)
        or type(obj["request_sha256"]) is not str
        or SHA.fullmatch(obj["request_sha256"]) is None
        or not _stamp(obj["request_created_utc"])
        <= _stamp(obj["sealed_at_utc"])
        <= _stamp(observed_at_utc)
    ):
        raise ValueError("intent binding")
    rid = _uuid(obj["request_id"])
    if (
        type(response_raw) is not bytes
        or not 0 < len(response_raw) <= MAX_RESPONSE_BYTES
    ):
        raise ValueError("response boundary")
    descriptor = (
        inspect_descriptor(response_raw, rid)
        if http_status == 200
        else {
            "state": "REVIEW",
            "reason": "HTTP_STATUS",
            "link_count": None,
            "request_ref_equal": False,
        }
    )
    return {
        "schema": RECEIPT_SCHEMA,
        "intent_sha256": expected_intent_sha256,
        "response_sha256": sha256(response_raw).hexdigest(),
        "response_bytes": len(response_raw),
        "observed_at_utc": observed_at_utc,
        "endpoint": ENDPOINT,
        "http_status": http_status,
        "evidence_kind": evidence_kind,
        "descriptor_state": descriptor["state"],
        "descriptor_reason": descriptor["reason"],
        "link_count": descriptor["link_count"],
        "request_ref_equal": descriptor["request_ref_equal"],
        "live_transport_attested": False,
        "owner_approval_attested": False,
        "catalog_verified": False,
        "market_complete": False,
        "automatic_get_allowed": False,
    }
