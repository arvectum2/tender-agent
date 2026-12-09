"""Append-only classified GET recovery. Never combine bytes from two GETs."""

import os
import re
from datetime import UTC, datetime, timedelta

from src.modules.daily_tender_run.soap_discovery.failure import Failure, FailureHold
from src.modules.daily_tender_run.soap_discovery.resumable import (
    CollectionHold,
    directory,
    js,
    put,
    syncdir,
)
from src.modules.daily_tender_run.soap_discovery.soap_projection import digest

TRANSIENT = frozenset(
    (
        Failure.DOWNLOAD_TIMEOUT,
        Failure.DOWNLOAD_NETWORK,
        Failure.DOWNLOAD_HTTP_RATE_LIMIT,
        Failure.DOWNLOAD_HTTP_TRANSIENT,
        Failure.DOWNLOAD_SIZE,
    )
)
CLASSIFIED = TRANSIENT | {Failure.DOWNLOAD_URL_GONE}
SHA = re.compile(r"[0-9a-f]{64}")


def delay_seconds(number):
    return min(3600, 60 * 2 ** min(number, 6))


def _checked_observation(value, reason, failed_at):
    """Verify the additive, redacted A01 observation before deriving any due time."""
    expected = {
        "schema",
        "reason",
        "channel",
        "stage",
        "observed_at_utc",
        "http_status",
        "body_sha256",
        "retry_not_before_utc",
        "absence_proven",
        "automatic_fallback_allowed",
    }
    kinds = {
        Failure.DOWNLOAD_HTTP_RATE_LIMIT.name: (429, "http_429"),
        Failure.DOWNLOAD_HTTP_TRANSIENT.name: (503, "http_503"),
    }
    if (
        type(value) is not dict
        or set(value) != expected
        or reason not in kinds
        or type(value["schema"]) is not int
        or value["schema"] != 1
        or type(value["http_status"]) is not int
        or (value["http_status"], value["reason"]) != kinds[reason]
        or value["channel"] != "soap"
        or value["stage"] != "attachment"
        or value["body_sha256"] is not None
        or value["absence_proven"] is not False
        or value["automatic_fallback_allowed"] is not False
    ):
        raise CollectionHold("retry_binding")

    def utc(raw):
        try:
            if type(raw) is not str:
                raise ValueError("clock")
            result = datetime.fromisoformat(raw)
            if result.utcoffset() != timedelta(0) or result.isoformat() != raw:
                raise ValueError("clock")
            return result
        except (ValueError, TypeError, OverflowError):
            raise CollectionHold("retry_binding") from None

    at = utc(value["observed_at_utc"])
    due = (
        None
        if value["retry_not_before_utc"] is None
        else utc(value["retry_not_before_utc"])
    )
    if at > failed_at or (due is not None and due < at):
        raise CollectionHold("retry_binding")
    return due


def failure_record(path, expected, exc, now, number):
    if type(exc) is not FailureHold or exc.code not in CLASSIFIED:
        return False
    if now.utcoffset() is None:
        raise CollectionHold("retry_clock")
    now = now.astimezone(UTC)
    delay = delay_seconds(number)
    observation = exc.access_failure
    provider_due = (
        None
        if observation is None
        else _checked_observation(observation, exc.code.name, now)
    )
    due = now + timedelta(seconds=delay) if exc.code in TRANSIENT else None
    if provider_due is not None:
        due = max(due, provider_due)
    put(
        path,
        js(
            {
                **expected,
                "reason": exc.code.name,
                "failed_at": now.isoformat(),
                "not_before": due.isoformat() if due is not None else None,
                **({"access_failure": observation} if observation is not None else {}),
            }
        ),
    )
    return True


def _failure(path, expected, record):
    e = record(path)
    if (
        set(e)
        != set(expected)
        | {"reason", "failed_at", "not_before"}
        | ({"access_failure"} if "access_failure" in e else set())
        or any(e.get(k) != v for k, v in expected.items())
        or e["reason"] not in {c.name for c in CLASSIFIED}
    ):
        raise CollectionHold("retry_binding")
    at = datetime.fromisoformat(e["failed_at"])
    due = (
        datetime.fromisoformat(e["not_before"]) if e["not_before"] is not None else None
    )
    provider_due = (
        _checked_observation(e["access_failure"], e["reason"], at)
        if "access_failure" in e
        else None
    )
    policy_due = at + timedelta(seconds=delay_seconds(expected.get("attempt", 0)))
    expected_due = (
        max(policy_due, provider_due) if provider_due is not None else policy_due
    )
    if (
        at.utcoffset() != timedelta(0)
        or (
            due is not None and (due.utcoffset() != timedelta(0) or due != expected_due)
        )
        or (due is None) != (e["reason"] == Failure.DOWNLOAD_URL_GONE.name)
    ):
        raise CollectionHold("retry_binding")
    return e, due


def state(d, i, expected, record):
    initial = d / f"archive-{i:08d}.failure.json"
    root = d / f"archive-{i:08d}.retries"
    if not os.path.lexists(initial):
        if os.path.lexists(root):
            raise CollectionHold("retry_binding")
        return None
    e, due = _failure(initial, expected, record)
    previous = digest(js(e))
    number = 0
    if os.path.lexists(root):
        directory(root)
        children = sorted(root.iterdir(), key=lambda p: p.name)
        for pos, p in enumerate(children, 1):
            if p.name != f"{pos:08d}" or due is None:
                raise CollectionHold("retry_binding")
            directory(p)
            number = pos
            start = {**expected, "attempt": pos, "previous_failure_sha256": previous}
            if record(p / "intent.json") != start:
                raise CollectionHold("retry_binding")
            success = p / "success.json"
            failed = p / "failure.json"
            if os.path.lexists(success):
                e = record(success)
                h = e.get("archive_sha256")
                if (
                    os.path.lexists(failed)
                    or pos != len(children)
                    or type(h) is not str
                    or not SHA.fullmatch(h)
                    or e != {**start, "archive_sha256": h}
                ):
                    raise CollectionHold("retry_binding")
                return {
                    "kind": "SUCCESS",
                    "number": pos,
                    "hash": h,
                    "proof": digest(js(e)),
                    "part": p / "archive.part",
                }
            if not os.path.lexists(failed):
                if pos != len(children):
                    raise CollectionHold("retry_binding")
                return {"kind": "UNCERTAIN", "number": pos}
            e, due = _failure(failed, start, record)
            previous = digest(js(e))
    return {
        "kind": "EXPIRED" if due is None else "RETRY",
        "number": number,
        "due": due,
        "previous": previous,
        "reason": e["reason"],
        "failed_at": e["failed_at"],
        "provider_pause": e.get("access_failure", {}).get("retry_not_before_utc")
        is not None,
    }


def begin(d, i, expected, s):
    if s["kind"] != "RETRY":
        raise CollectionHold("retry_binding")
    root = d / f"archive-{i:08d}.retries"
    if not os.path.lexists(root):
        root.mkdir(mode=0o700)
        syncdir(d)
    directory(root)
    p = root / f"{s['number'] + 1:08d}"
    p.mkdir(mode=0o700)
    syncdir(root)
    start = {
        **expected,
        "attempt": s["number"] + 1,
        "previous_failure_sha256": s["previous"],
    }
    put(p / "intent.json", js(start))
    return p, start
