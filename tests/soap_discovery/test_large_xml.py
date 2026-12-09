import io
from dataclasses import replace

import pytest

from src.modules.daily_tender_run.soap_discovery import xml_stream
from src.modules.daily_tender_run.soap_discovery.cancellation import (
    APPLICATION,
    PURCHASE,
    project_event,
    project_event_tree,
)
from src.modules.daily_tender_run.soap_discovery.soap_projection import (
    MAX_XML,
    ProjectionError,
    digest,
    project,
    project_tree,
)

from .test_cancellation import event
from .test_soap_projection import xml44, xml223

HASH = "a" * 64


def expand(raw):
    # Unknown subtree inside a document; validate every byte, not just header.
    i = raw.rfind(b"</")
    return raw[:i] + b"<!--" + b"x" * (MAX_XML + 100) + b"-->" + raw[i:]


@pytest.mark.parametrize(
    "raw,law", [(xml44(), "44fz"), (xml223(), "223fz"), (xml223(multi=True), "223fz")]
)
def test_large_notice_equivalent(raw, law):
    big = expand(raw)
    ticks = []
    root, h = xml_stream.parse_stream(
        io.BytesIO(big), len(big), lambda: ticks.append(1)
    )
    assert h == digest(big) and len(ticks) > 16
    assert project_tree(root, h, law, HASH, "n.xml") == replace(
        project(raw, law, HASH, "n.xml"), xml_sha256=h
    )


@pytest.mark.parametrize("kind", [PURCHASE, APPLICATION])
def test_large_cancellation_equivalent(kind):
    raw = event(kind)
    big = expand(raw)
    root, h = xml_stream.parse_stream(io.BytesIO(big), len(big))
    assert project_event_tree(root, h, HASH, "n.xml", kind) == replace(
        project_event(raw, HASH, "n.xml", kind), xml_sha256=digest(big)
    )


@pytest.mark.parametrize(
    "mut",
    [
        lambda x: x.replace(
            b"</purchaseNumber>",
            b'</purchaseNumber><purchaseNumber xmlns="urn:fake">OTHER</purchaseNumber>',
        ),
        lambda x: x.replace(b"</export>", b"<extra/></export>"),
        lambda x: x.replace(b"</purchaseObjectInfo>", b"<extra/></purchaseObjectInfo>"),
        lambda x: x.replace(
            b"</purchaseObjectInfo>", b" " + b"X" * 17000 + b"</purchaseObjectInfo>"
        ),
        lambda x: x + b"<extra/>",
        lambda x: b"<!DOCTYPE export>" + x,
        lambda x: x + b"\xff",
        lambda x: b'<?xml version="1.0" encoding="ISO-8859-1"?>' + x,
    ],
)
def test_invalid_large_not_accepted(mut):
    raw = mut(expand(xml44()))
    with pytest.raises(ProjectionError):
        root, h = xml_stream.parse_stream(io.BytesIO(raw), len(raw))
        project_tree(root, h, "44fz", HASH, "n.xml")


def test_chunk_boundaries_and_trim(monkeypatch):
    monkeypatch.setattr(xml_stream, "CHUNK", 7)
    raw = (
        xml44()
        .replace(b"<purchaseNumber>", b"<purchaseNumber>   ")
        .replace(b"</purchaseNumber>", b"  </purchaseNumber>")
    )
    root, h = xml_stream.parse_stream(io.BytesIO(raw), len(raw))
    assert project_tree(root, h, "44fz", HASH, "n.xml") == project(
        raw, "44fz", HASH, "n.xml"
    )
    raw = raw.replace(b"</export>", b"<!--<!DOCTYPE x>--></export>")
    with pytest.raises(ProjectionError, match="xml_forbidden"):
        xml_stream.parse_stream(io.BytesIO(raw), len(raw))


def test_large_irrelevant_tree_not_retained():
    raw = xml44()
    i = raw.index(b"</epNotificationEF2020>")
    raw = (
        raw[:i]
        + b"<ignored>"
        + b"<item><payload>unneeded</payload></item>" * 200000
        + b"</ignored>"
        + raw[i:]
    )
    root, h = xml_stream.parse_stream(io.BytesIO(raw), len(raw))
    assert len(list(root.iter())) < 50 and h == digest(raw)
    assert (
        project_tree(root, h, "44fz", HASH, "n.xml").registry == "0123456789012345678"
    )
