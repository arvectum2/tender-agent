"""Incremental listing POST. Appended URLs remain provisional until EOF validation."""

import codecs
import ssl
from contextlib import closing
from http.client import IncompleteRead
from urllib.error import HTTPError, URLError
from urllib.request import HTTPSHandler, ProxyHandler, Request, build_opener
from xml.parsers import expat

from src.modules.daily_tender_run.soap_discovery.deadline_https import (
    DeadlineHTTPSHandler,
)
from src.modules.daily_tender_run.soap_discovery.failure import Failure, FailureHold
from src.modules.daily_tender_run.soap_discovery.official_transport import (
    NoRedirect,
    origin,
)
from src.modules.daily_tender_run.soap_discovery.resumable import CollectionHold
from src.shared.network.http_client import create_urllib_context

CHUNK = 256 * 1024
SUMMARY = {"faultstring", "message", "errormessage", "description", "resultmessage"}
TOKENS = ("validation", "валидац", "schema", "xsd")


def http_reason(status):
    return (
        "http_auth"
        if status in (401, 403)
        else "http_rate_limit"
        if status == 429
        else "http_status"
    )


def stream_post(url, headers, body, *, space, progress, provider_window=None):
    origin(url)
    ctx, _ = create_urllib_context(url)
    if ctx.verify_mode != ssl.CERT_REQUIRED or not ctx.check_hostname:
        raise CollectionHold("tls_policy")
    handler = (
        DeadlineHTTPSHandler(context=ctx, provider_window=provider_window)
        if provider_window is not None
        else HTTPSHandler(context=ctx)
    )
    opener = build_opener(ProxyHandler({}), handler, NoRedirect())
    try:
        request = Request(url, headers=headers, data=body, method="POST")
        timeout = min(8, provider_window()) if provider_window is not None else 8
        with opener.open(request, timeout=timeout) as r:
            if r.status != 200:
                raise CollectionHold(http_reason(r.status))
            size = r.headers.get("Content-Length")
            total = 0
            if size is not None and not size.isdecimal():
                raise CollectionHold("size_cap_or_truncation")
            while True:
                if not space():
                    raise CollectionHold("disk_admission")
                block = r.read1(CHUNK)
                if not block:
                    break
                total += len(block)
                if size is not None and total > int(size):
                    raise CollectionHold("size_cap_or_truncation")
                progress()
                yield block
            if size is not None and total != int(size):
                raise CollectionHold("size_cap_or_truncation")
    except HTTPError as exc:
        raise CollectionHold(http_reason(exc.code)) from None
    except IncompleteRead:
        raise CollectionHold("size_cap_or_truncation") from None
    except ConnectionError:
        raise CollectionHold("transport_error") from None
    except URLError as exc:
        raise CollectionHold(
            "tls_error"
            if isinstance(exc.reason, ssl.SSLError)
            else "transport_timeout"
            if isinstance(exc.reason, TimeoutError)
            else "transport_error"
        ) from None
    except ssl.SSLError:
        raise CollectionHold("tls_error") from None
    except TimeoutError:
        raise CollectionHold("transport_timeout") from None


class Frame:
    def __init__(self, name, ordinal):
        self.name = name
        self.ordinal = ordinal
        self.parts = []
        self.child = False
        self.tail = ""
        self.summary_hit = False
        self.validation = False
        self.nonblank = False
        self.boolean = ""
        self.whitespace = False
        self.check = "validation" in name or "schema" in name or name == "error"

    def feed(self, text):
        if self.child:
            return
        if self.name == "archiveurl":
            self.parts.append(text)
        if self.name == "nodata":
            for ch in text:
                if ch.isspace():
                    if self.boolean:
                        self.whitespace = True
                elif len(self.boolean) < 5:
                    if self.whitespace:
                        self.boolean = "xxxxx"
                    else:
                        self.boolean += ch.lower()
        if self.check or self.name in SUMMARY:
            combined = self.tail + text.lower()
            self.nonblank = self.nonblank or bool(text.strip())
            if self.name in SUMMARY:
                self.summary_hit = self.summary_hit or any(
                    t in combined for t in TOKENS
                )
            if self.check:
                self.validation = self.validation or any(
                    t in combined for t in TOKENS + ("order",)
                )
            self.tail = combined[-16:]


def parse_listing(chunks, append):
    stack = []
    responses = 0
    response_depth = 0
    links = 0
    fault = False
    error = False
    no_data = False
    no_data_ordinal = None
    summary_ordinal = None
    summary_hit = False
    ordinal = 0
    validation = False
    bad_scope = False
    parser = expat.ParserCreate(namespace_separator="}")

    def forbidden(*args):
        raise CollectionHold("soap_xml_forbidden")

    def declaration(version, encoding, standalone):
        if encoding is not None and encoding.lower() != "utf-8":
            raise CollectionHold("soap_xml_forbidden")

    def start(tag, attrs):
        nonlocal responses, response_depth, fault, error, bad_scope, ordinal
        name = tag.rsplit("}", 1)[-1]
        if stack:
            stack[-1].child = True
        ordinal += 1
        stack.append(Frame(name.lower(), ordinal))
        if name == "getDocsByOrgRegionResponse":
            responses += 1
            if responses == 1:
                response_depth = len(stack)
        if name == "Fault":
            fault = True
        if name == "errorInfo":
            error = True
        if name.lower() == "archiveurl" and not response_depth:
            bad_scope = True

    def end(tag):
        nonlocal \
            response_depth, \
            links, \
            no_data, \
            validation, \
            bad_scope, \
            no_data_ordinal, \
            summary_ordinal, \
            summary_hit
        f = stack.pop()
        validation = validation or f.validation
        if (
            f.name in SUMMARY
            and f.nonblank
            and (summary_ordinal is None or f.ordinal < summary_ordinal)
        ):
            summary_ordinal = f.ordinal
            summary_hit = f.summary_hit
        if f.name == "archiveurl":
            if f.child or not response_depth:
                bad_scope = True
            elif not bad_scope:
                url = "".join(f.parts).strip()
                if url:
                    append(url)
                    links += 1
        elif (
            f.name == "nodata"
            and f.boolean
            and (no_data_ordinal is None or f.ordinal < no_data_ordinal)
        ):
            no_data_ordinal = f.ordinal
            no_data = f.boolean == "true"
        if response_depth == len(stack) + 1:
            response_depth = 0

    def data(text):
        if stack:
            stack[-1].feed(text)

    parser.StartElementHandler = start
    parser.EndElementHandler = end
    parser.CharacterDataHandler = data
    parser.StartDoctypeDeclHandler = forbidden
    parser.EntityDeclHandler = forbidden
    parser.ExternalEntityRefHandler = forbidden
    parser.XmlDeclHandler = declaration
    decoder = codecs.getincrementaldecoder("utf-8-sig")("strict")
    tail = ""
    try:
        for block in chunks:
            t = decoder.decode(block)
            combined = tail + t.upper()
            if "\x00" in combined or "<!DOCTYPE" in combined or "<!ENTITY" in combined:
                forbidden()
            tail = combined[-10:]
            parser.Parse(t, False)
        parser.Parse(decoder.decode(b"", final=True), True)
    except (UnicodeError, expat.ExpatError):
        raise FailureHold(Failure.LISTING_RESPONSE_INVALID) from None
    if fault:
        raise FailureHold(Failure.LISTING_SOAP_FAULT)
    if responses != 1 or bad_scope:
        raise FailureHold(Failure.LISTING_RESPONSE_INVALID)
    if validation or summary_hit or error:
        raise FailureHold(Failure.LISTING_PROVIDER_ERROR)
    if no_data:
        raise FailureHold(Failure.LISTING_NO_DATA)
    if not links:
        raise FailureHold(Failure.LISTING_NO_ARCHIVE)
    return "completed"


def collect(url, headers, body, append, *, space, progress, provider_window=None):
    with closing(
        stream_post(
            url,
            headers,
            body,
            space=space,
            progress=progress,
            **(
                {"provider_window": provider_window}
                if provider_window is not None
                else {}
            ),
        )
    ) as chunks:
        return parse_listing(chunks, append)
