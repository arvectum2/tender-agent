"""Bounded reconnects for the exact local Gemma inference endpoint.

Launchd owns recovery; this never restarts services or replays a report.
"""

from __future__ import annotations

import errno
import io
import json
import logging
import time
import urllib.error
import urllib.request
from http.client import HTTPException, IncompleteRead

ENDPOINT = "http://127.0.0.1:8081/v1/chat/completions"
MODEL = "arvectum-gemma4-12b-it-qat-q4_0"
WAKE_DELAYS = (10, 20, 40)
WAKE_BUDGET_SECONDS = 90
_LOG = logging.getLogger(__name__)


class LocalWakeRecoveryExhausted(OSError):
    """No response after bounded reconnect; stop the current attempt."""


class _NoRedirect(urllib.request.HTTPRedirectHandler):
    def redirect_request(self, req, fp, code, msg, headers, newurl):
        return None


def _direct_open(request, timeout):
    return urllib.request.build_opener(
        urllib.request.ProxyHandler({}), _NoRedirect()
    ).open(request, timeout=timeout)


def _loading_response(exc: urllib.error.HTTPError) -> bool:
    # Exact llama.cpp pre-routing response: inference has not started.
    # Preserve the bounded body for existing error handling on mismatch.
    if exc.code != 503 or exc.url != ENDPOINT or exc.fp is None:
        return False
    content_type = (exc.headers or {}).get("Content-Type", "")
    if content_type.split(";", 1)[0].strip().lower() != "application/json":
        return False
    raw = b""
    failure = None
    try:
        raw = exc.read(4097)
    except (OSError, HTTPException, ValueError) as error:
        failure = type(error).__name__
        if isinstance(error, IncompleteRead) and isinstance(error.partial, bytes):
            raw = error.partial[:4097]
    finally:
        try:
            exc.close()
        except (OSError, HTTPException, ValueError) as error:
            failure = failure or type(error).__name__

    length = (exc.headers or {}).get("Content-Length")
    # Never convert an unbounded or non-ASCII header to int. The accepted
    # body is <=4096 bytes; compare canonical ASCII decimal strings.
    if length is not None and (
        not length.isascii()
        or not length.isdecimal()
        or len(length) > 16
        or (length.lstrip("0") or "0") != str(len(raw))
    ):
        failure = failure or "invalid, incomplete or oversized declared body"
    if len(raw) > 4096:
        failure = failure or "body exceeds diagnostic limit"

    def unique_object(pairs):
        result = {}
        for key, value in pairs:
            if key in result:
                raise ValueError("duplicate JSON key")
            result[key] = value
        return result

    try:
        payload = (
            json.loads(raw, object_pairs_hook=unique_object) if not failure else None
        )
    except (ValueError, UnicodeError, RecursionError):
        payload = None
    if payload == {
        "error": {
            "message": "Loading model",
            "type": "unavailable_error",
            "code": 503,
        }
    }:
        return True
    # Preserve status and bounded available bytes, even on transport failure
    # after headers. Never classify an incomplete body as a wake response.
    original = urllib.error.HTTPError(
        exc.url, exc.code, exc.reason, exc.headers, io.BytesIO(raw)
    )
    if failure:
        original.add_note("503 body diagnostic incomplete: " + failure)
    raise original from exc


def _wake_failure(exc: BaseException) -> bool:
    if isinstance(exc, urllib.error.HTTPError):
        return _loading_response(exc)
    reason = exc.reason if isinstance(exc, urllib.error.URLError) else exc
    # Missing response headers do not prove the server did not accept POST.
    # Only connection refusal or an exact pre-routing loading response qualify.
    return (
        isinstance(reason, ConnectionRefusedError)
        and reason.errno == errno.ECONNREFUSED
    )


def open_completion(request, *, model: str, timeout: int):
    """Retry connection refusal, only for pinned loopback Gemma.

    Keep original inference socket timeout, add up to 90s to the
    attempt-start deadline. Ambiguous disconnects and response-body failures are not replayed.
    Only the exact pre-routing Loading model 503 is retryable. Other
    HTTP errors, timeouts and other models/origins retain existing behavior.
    """
    if request.full_url != ENDPOINT or model != MODEL or request.get_method() != "POST":
        return urllib.request.urlopen(request, timeout=timeout)

    deadline = time.monotonic() + timeout + WAKE_BUDGET_SECONDS
    reconnect_deadline = None
    for attempt in range(len(WAKE_DELAYS) + 1):
        now = time.monotonic()
        remaining = deadline - now
        if remaining <= 0 or (
            reconnect_deadline is not None and now >= reconnect_deadline
        ):
            raise LocalWakeRecoveryExhausted("Local Gemma reconnect budget exhausted")
        try:
            return _direct_open(request, timeout=min(timeout, remaining))
        except OSError as exc:
            if not _wake_failure(exc):
                raise
            if reconnect_deadline is None:
                reconnect_deadline = time.monotonic() + WAKE_BUDGET_SECONDS
            if attempt == len(WAKE_DELAYS):
                raise LocalWakeRecoveryExhausted(
                    "Local Gemma unavailable after bounded wake reconnects"
                ) from exc
            delay = WAKE_DELAYS[attempt]
            if time.monotonic() + delay >= min(deadline, reconnect_deadline):
                raise LocalWakeRecoveryExhausted(
                    "Local Gemma reconnect budget exhausted"
                ) from exc
            _LOG.warning(
                "Local Gemma reconnect %d/%d after %ds",
                attempt + 1,
                len(WAKE_DELAYS),
                delay,
            )
            time.sleep(delay)
    raise AssertionError("unreachable")
