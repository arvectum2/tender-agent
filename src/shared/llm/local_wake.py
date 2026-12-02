"""Bounded reconnects for the exact local Gemma inference endpoint.

Launchd owns recovery; this never restarts services or replays a report.
"""

from __future__ import annotations

import errno
import logging
import time
import urllib.error
import urllib.request
from http.client import RemoteDisconnected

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


def _wake_failure(exc: BaseException) -> bool:
    if isinstance(exc, urllib.error.HTTPError):
        return False
    reason = exc.reason if isinstance(exc, urllib.error.URLError) else exc
    return isinstance(reason, RemoteDisconnected) or (
        isinstance(reason, OSError) and reason.errno == errno.ECONNREFUSED
    )


def open_completion(request, *, model: str, timeout: int):
    """Retry pre-response disconnect/refusal, only for pinned loopback Gemma.

    Keep original inference socket timeout, add up to 90s to the
    attempt-start deadline. Reading a response body is not replayed.
    HTTP errors, timeouts, other models/origins retain existing behavior.
    """
    if request.full_url != ENDPOINT or model != MODEL or request.get_method() != "POST":
        return urllib.request.urlopen(request, timeout=timeout)

    deadline = time.monotonic() + timeout + WAKE_BUDGET_SECONDS
    reconnect_deadline = None
    for attempt in range(len(WAKE_DELAYS) + 1):
        remaining = deadline - time.monotonic()
        if remaining <= 0:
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
