"""Shared EIS access observations; a failure is never proof of absence.
No retries, source calls, raw response text, cookies or URL in this contract.
"""

from __future__ import annotations

import hashlib
import html
import re
import ssl
from datetime import UTC, datetime
from email.utils import parsedate_to_datetime
from enum import StrEnum
from html.parser import HTMLParser
from pathlib import PurePath
from typing import ClassVar
from urllib.error import HTTPError, URLError
from urllib.parse import urlsplit


class AccessReason(StrEnum):
    ANUBIS = "anubis_challenge"
    CAPTCHA = "captcha_challenge"
    HTTP_403 = "http_403"
    HTTP_429 = "http_429"
    HTTP_503 = "http_503"
    HTTP_OTHER = "http_other"
    TLS = "tls_error"
    TIMEOUT = "timeout"
    TRANSPORT = "transport_error"
    EMPTY_BODY = "empty_body"
    UNEXPECTED_HTML = "unexpected_html"
    UNVERIFIED_LAYOUT = "unverified_layout"
    UNVERIFIED_FORMAT = "unverified_format"


def eis_url(url: str) -> bool:
    try:
        host = urlsplit(url).hostname or ""
        return host == "zakupki.gov.ru" or host.endswith(".zakupki.gov.ru")
    except ValueError:
        return False


def challenge_reason(body: str) -> AccessReason | None:
    lower = body.lower()
    if any(
        x in lower
        for x in (
            "/.within.website/x/cmd/anubis/",
            "anubis_challenge",
            "anubis-challenge",
            "anubis_version",
        )
    ):
        return AccessReason.ANUBIS
    visible = html.unescape(re.sub(r"<[^>]+>", " ", lower))
    visible = " ".join(visible.split())
    if (
        "проверяем, что вы не робот" in visible
        or "проверяем что вы не робот" in visible
        or "making sure you're not a bot" in visible
        or "making sure you are not a bot" in visible
        or (
            "anubis" in visible
            and ("checking your browser" in visible or "проверка" in visible)
        )
    ):
        return AccessReason.ANUBIS
    if any(
        x in lower
        for x in (
            "g-recaptcha",
            "cf-turnstile",
            "h-captcha",
            "recaptcha verification",
            "captcha проверка",
            "пройдите проверку captcha",
        )
    ):
        return AccessReason.CAPTCHA
    if any(
        x in visible
        for x in (
            "verify you are human",
            "verify that you are human",
            "подтвердите, что вы не робот",
            "проверка captcha",
        )
    ):
        return AccessReason.CAPTCHA
    if any(x in lower for x in ("captcha", "turnstile", "recaptcha")):
        return AccessReason.CAPTCHA
    return None


def http_reason(status: int | None) -> AccessReason | None:
    if status is None or 200 <= status < 300:
        return None
    return {
        403: AccessReason.HTTP_403,
        429: AccessReason.HTTP_429,
        503: AccessReason.HTTP_503,
    }.get(status, AccessReason.HTTP_OTHER)


def exception_reason(exc: Exception) -> AccessReason:
    if isinstance(exc, HTTPError):
        return http_reason(exc.code) or AccessReason.TRANSPORT
    cause = exc.reason if isinstance(exc, URLError) else exc
    if isinstance(cause, ssl.SSLError):
        return AccessReason.TLS
    if isinstance(cause, TimeoutError):
        return AccessReason.TIMEOUT
    # Some transports wrap these conditions in strings. Never retain the text.
    message = str(cause).lower()
    if any(
        x in message
        for x in (
            "certificate verify failed",
            "certificate_verify_failed",
            "err_cert_",
            "ssl error",
            "tls error",
        )
    ):
        return AccessReason.TLS
    if (
        "timed out" in message
        or "timeout" in message
        or type(cause).__name__ == "TimeoutError"
    ):
        return AccessReason.TIMEOUT
    return AccessReason.TRANSPORT


def _retry_at(value: str | None, now: datetime) -> str | None:
    if not isinstance(value, str) or len(value) > 128:
        return None
    try:
        if value.isascii() and value.isdecimal():
            from datetime import timedelta

            when = now + timedelta(seconds=int(value))
        else:
            when = parsedate_to_datetime(value)
            if when.tzinfo is None:
                return None
        return max(when.astimezone(UTC), now).isoformat()
    except (ValueError, OverflowError, TypeError):
        return None


def observe(
    reason: AccessReason,
    *,
    channel: str,
    stage: str,
    status: int | None = None,
    body: bytes | None = None,
    retry_after: str | None = None,
) -> dict:
    if channel not in {
        "public_http",
        "browser",
        "soap",
        "operator",
        "stored",
    } or stage not in {"search", "card", "inventory", "attachment", "listing"}:
        raise ValueError("invalid access observation scope")
    now = datetime.now(UTC)
    return {
        "schema": 1,
        "reason": reason.value,
        "channel": channel,
        "stage": stage,
        "observed_at_utc": now.isoformat(),
        "http_status": status,
        "body_sha256": hashlib.sha256(body).hexdigest() if body is not None else None,
        "retry_not_before_utc": _retry_at(retry_after, now),
        "absence_proven": False,
        "automatic_fallback_allowed": False,
    }


def page_stage(url: str) -> str:
    path = urlsplit(url).path.lower()
    return (
        "search"
        if "extendedsearch" in path
        else "inventory"
        if "documents" in path
        else "card"
    )


class _ZeroMarkers(HTMLParser):
    """Accept only closed, visible, leaf marker elements; never raw text or comments."""

    expected: ClassVar[dict[str, str]] = {
        "search-results__total": "div",
        "search-registry-entrys-block": "div",
        "noRecords": "p",
    }
    void: ClassVar[set[str]] = {
        "area",
        "base",
        "br",
        "col",
        "embed",
        "hr",
        "img",
        "input",
        "link",
        "meta",
        "param",
        "source",
        "track",
        "wbr",
    }

    def __init__(self):
        super().__init__(convert_charrefs=True)
        self.stack = []
        self.values = {k: [] for k in self.expected}
        self.invalid = False

    def handle_starttag(self, tag, attrs):
        if len(self.stack) >= 256:
            raise ValueError("unverified HTML nesting")
        if len(attrs) != len(dict(attrs)):
            self.invalid = True
        attrs = dict(attrs)
        classes = set((attrs.get("class") or "").split())
        style = re.sub(r"\s+", "", (attrs.get("style") or "").lower())
        hidden = (
            tag
            in {
                "head",
                "script",
                "style",
                "template",
                "noscript",
                "textarea",
                "title",
                "iframe",
                "xmp",
                "object",
                "svg",
                "select",
                "option",
                "optgroup",
                "plaintext",
            }
            or (tag in {"details", "dialog"} and "open" not in attrs)
            or bool(
                classes
                & {"hidden", "d-none", "invisible", "visually-hidden", "sr-only"}
            )
            or "hidden" in attrs
            or "inert" in attrs
            or (attrs.get("aria-hidden") or "").lower() == "true"
            or "display:none" in style
            or "visibility:hidden" in style
            or bool(self.stack and self.stack[-1][1])
        )
        for frame in self.stack:
            if frame[2]:
                self.invalid = True
        if tag in self.void:
            return
        marker = next(
            (
                k
                for k, t in self.expected.items()
                if not hidden and tag == t and k in classes
            ),
            None,
        )
        self.stack.append((tag, hidden, marker, []))

    def handle_startendtag(self, tag, attrs):
        self.handle_starttag(tag, attrs)
        if tag not in self.void:
            self.invalid = True
            self.handle_endtag(tag)

    def handle_data(self, data):
        if self.stack and self.stack[-1][2]:
            self.stack[-1][3].append(data)

    def handle_endtag(self, tag):
        if tag in self.void:
            return
        for i in range(len(self.stack) - 1, -1, -1):
            if self.stack[i][0] == tag:
                for frame in self.stack[i + 1 :]:
                    if frame[2] or frame[1]:
                        self.invalid = True
                _, _, marker, data = self.stack[i]
                del self.stack[i:]
                if marker:
                    self.values[marker].append(" ".join("".join(data).split()))
                return


def explicit_zero_html(body: str) -> bool:
    lower = body.lower()
    if challenge_reason(body) or any(
        x in lower
        for x in (
            "your browser does not support javascript",
            "ваш браузер не поддерживает javascript",
            "включите javascript",
            "this site requires javascript",
        )
    ):
        return False
    parser = _ZeroMarkers()
    try:
        parser.feed(body)
        parser.close()
    except (ValueError, AssertionError):
        return False
    # Every detected call must have a recognizable literal zero count. Unknown
    # argument shapes are ambiguity, not evidence that the count is absent.
    # HTML attributes are entity-decoded before use. Decode once for a
    # conservative contradiction scan, never for structural zero markers.
    # This also treats suspicious decoded text outside attributes as ambiguous.
    count_evidence = html.unescape(body)
    csv_calls = re.findall(r"\bdownloadCsv\s*\(", count_evidence, re.IGNORECASE)
    csv_counts = re.findall(
        r"""\bdownloadCsv\s*\([^)]*?,\s*(?:["'](\d+)["']|(\d+))\s*\)""",
        count_evidence,
        re.IGNORECASE | re.DOTALL,
    )
    return (
        not parser.invalid
        and not any(frame[2] for frame in parser.stack)
        and parser.values
        == {
            "search-results__total": ["0 записей"],
            "search-registry-entrys-block": [""],
            "noRecords": ["Поиск не дал результатов"],
        }
        and len(csv_calls) == len(csv_counts)
        and all((quoted or numeric) == "0" for quoted, numeric in csv_counts)
    )


def attachment_reason(
    body: bytes,
    content_type: str = "",
    *,
    file_name: str | None = None,
    pinned_sha256: str | None = None,
) -> AccessReason | None:
    if not body:
        return AccessReason.EMPTY_BODY
    mime = content_type.split(";", 1)[0].strip().lower()
    prefix = body[:65536].decode("utf-8-sig", errors="replace").lstrip().lower()
    if (
        mime in {"text/html", "application/xhtml+xml"}
        or re.search(
            r"<(?:!doctype\s+html\b|/?(?:html|head|body|div|script|form|iframe|h[1-6]|p|span|title|meta|link)\b)",
            prefix,
        )
        and (prefix.startswith("<") or mime.startswith("text/"))
    ):
        return (
            challenge_reason(body.decode("utf-8", errors="replace"))
            or AccessReason.UNEXPECTED_HTML
        )
    if file_name is None:
        return None  # Restricted 223 path retains its existing independent binary gate.
    ole = bytes.fromhex("d0cf11e0a1b11ae1")
    zip_magic = (b"PK\x03\x04", b"PK\x05\x06")
    signatures = {
        ".pdf": (b"%PDF-",),
        ".doc": (ole,),
        ".xls": (ole,),
        ".ppt": (ole,),
        **dict.fromkeys(
            (".docx", ".xlsx", ".pptx", ".odt", ".ods", ".odp", ".zip"), zip_magic
        ),
        ".rar": (b"Rar!\x1a\x07\x00", b"Rar!\x1a\x07\x01\x00"),
        ".7z": (b"7z\xbc\xaf\x27\x1c",),
        ".rtf": (b"{\\rtf",),
        ".png": (b"\x89PNG\r\n\x1a\n",),
        ".jpg": (b"\xff\xd8\xff",),
        ".jpeg": (b"\xff\xd8\xff",),
        ".gif": (b"GIF87a", b"GIF89a"),
        ".tif": (b"II*\x00", b"MM\x00*"),
        ".tiff": (
            b"II*\x00",
            b"MM\x00*",
        ),
    }
    expected = signatures.get(PurePath(file_name).suffix.lower())
    if expected:
        return None if body.startswith(expected) else AccessReason.UNVERIFIED_FORMAT
    # Unrecognized formats cannot acquire trust from filename or HTTP 200 alone.
    if pinned_sha256 and hashlib.sha256(body).hexdigest() == pinned_sha256:
        return None
    return AccessReason.UNVERIFIED_FORMAT


class AccessFailure(ValueError):
    """Carry safe typed evidence through existing exception boundaries."""

    def __init__(self, observation: dict):
        self.observation = observation
        super().__init__(observation["reason"])
