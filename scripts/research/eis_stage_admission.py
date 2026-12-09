"""Policy for existing isolated QueueStore; no source or launch authority."""

import json
import re
from datetime import UTC, datetime, timedelta

from src.tender_research.eis_access import AccessReason

NETWORK_STAGES = {
    "discover": {"search", "listing"},
    "detail": {"card", "inventory"},
    "attachment": {"attachment"},
}
CHANNELS = {"public_http", "browser", "soap"}
TRANSIENT = {
    AccessReason.HTTP_429,
    AccessReason.HTTP_503,
    AccessReason.TIMEOUT,
    AccessReason.TRANSPORT,
}
MAX_ATTEMPTS = 3
FIELDS = {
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


def valid_scope(channel, stage, access_stage):
    if type(channel) is not str or type(access_stage) is not str:
        return False
    if channel not in CHANNELS or access_stage not in NETWORK_STAGES.get(stage, set()):
        return False
    return (
        access_stage
        in {
            "public_http": {"search", "card", "inventory", "attachment"},
            "browser": {"search", "card", "inventory"},
            "soap": {"listing", "attachment"},
        }[channel]
    )


def utc(value):
    if type(value) is not str:
        raise ValueError("invalid access clock")
    try:
        t = datetime.fromisoformat(value)
        if t.utcoffset() != timedelta(0) or t.isoformat() != value:
            raise ValueError("invalid access clock")
        return t
    except (ValueError, TypeError, OverflowError):
        raise ValueError("invalid access clock") from None


def clock():
    return datetime.now(UTC)


def validate(value, row, now):
    if (
        type(value) is not dict
        or set(value) != FIELDS
        or type(value["schema"]) is not int
        or value["schema"] != 1
    ):
        raise ValueError("invalid access observation")
    if (
        value["channel"] != row["access_channel"]
        or value["stage"] != row["access_stage"]
        or not valid_scope(value["channel"], row["stage"], value["stage"])
    ):
        raise ValueError("access scope mismatch")
    if type(value["reason"]) is not str or value["reason"] not in {
        r.value for r in AccessReason
    }:
        raise ValueError("invalid access reason")
    reason = AccessReason(value["reason"])
    if (
        value["absence_proven"] is not False
        or value["automatic_fallback_allowed"] is not False
    ):
        raise ValueError("invalid access flags")
    status = value["http_status"]
    digest = value["body_sha256"]
    if status is not None and (type(status) is not int or not 100 <= status <= 599):
        raise ValueError("invalid access status")
    if (
        reason in (AccessReason.TIMEOUT, AccessReason.TRANSPORT, AccessReason.TLS)
        and status is not None
    ):
        raise ValueError("access status mismatch")
    if reason == AccessReason.HTTP_OTHER and status in (None, 200, 403, 429, 503):
        raise ValueError("access status mismatch")
    if reason in (
        AccessReason.HTTP_403,
        AccessReason.HTTP_429,
        AccessReason.HTTP_503,
    ) and status != int(reason.value[-3:]):
        raise ValueError("access status mismatch")
    if status in (403, 429, 503) and reason not in (
        AccessReason.HTTP_403,
        AccessReason.HTTP_429,
        AccessReason.HTTP_503,
        AccessReason.ANUBIS,
        AccessReason.CAPTCHA,
    ):
        raise ValueError("access status mismatch")
    if digest is not None and (
        type(digest) is not str or re.fullmatch(r"[0-9a-f]{64}", digest) is None
    ):
        raise ValueError("invalid body digest")
    at = utc(value["observed_at_utc"])
    due = (
        None
        if value["retry_not_before_utc"] is None
        else utc(value["retry_not_before_utc"])
    )
    if not utc(row["started_at"]) <= at <= now or (due is not None and due < at):
        raise ValueError("access clock mismatch")
    return reason, due, json.dumps(value, sort_keys=True, separators=(",", ":"))


def tick(db):
    now = clock()
    row = db.execute("SELECT * FROM eis_access_gate WHERE singleton=1").fetchone()
    if row is None:
        raise ValueError("missing access gate")
    if row["last_clock"] is not None and now < utc(row["last_clock"]):
        raise ValueError("access clock rollback")
    db.execute(
        "UPDATE eis_access_gate SET last_clock=? WHERE singleton=1", (now.isoformat(),)
    )
    return now, row


def stop(db):
    if (
        db.execute("UPDATE eis_access_gate SET stopped=1 WHERE singleton=1").rowcount
        != 1
    ):
        raise ValueError("missing access gate")


def blocked(gate, now):
    return bool(gate["stopped"]) or (
        gate["not_before"] is not None and now < utc(gate["not_before"])
    )


def failure_policy(reason, attempts, now, provider_due):
    if reason not in TRANSIENT or attempts >= MAX_ATTEMPTS:
        return None
    due = now + timedelta(seconds=60 * 2 ** (attempts - 1))
    return max(due, provider_due) if provider_due is not None else due


def public_discovery_interruption(row, attempt, result):
    """Validate exact public search scope, not arbitrary raw or completed results."""
    from src.tender_research.providers.public_44fz_search import PublicSearchStatus
    from src.tender_research.registry_discovery import (
        DiscoveredRegistryNumber,
        DiscoveryResult,
    )

    if (
        row is None
        or row["status"] != "running"
        or row["attempt"] != attempt
        or row["source"] != "eis"
        or row["stage"] != "discover"
        or row["namespace"] not in ("44fz", "223fz")
        or row["access_channel"] != "public_http"
        or row["access_stage"] != "search"
    ):
        raise ValueError("discovery interruption attempt mismatch")
    namespace = row["namespace"]
    source = "external_public_" + namespace
    failures = (
        PublicSearchStatus.BLOCKED,
        PublicSearchStatus.TIMEOUT,
        PublicSearchStatus.BAD_GATEWAY,
        PublicSearchStatus.CAPTCHA,
        PublicSearchStatus.PARSE_ERROR,
        PublicSearchStatus.NETWORK_ERROR,
        PublicSearchStatus.UNSUPPORTED_LAYOUT,
        PublicSearchStatus.MANUAL_OPEN_REQUIRED,
        PublicSearchStatus.CAPTCHA_OR_BLOCKED,
        PublicSearchStatus.JS_HEAVY,
    )
    if (
        type(result) is not DiscoveryResult
        or result.coverage_incomplete is not True
        or result.selected_source != source
        or result.selected_source_type != source
        or result.is_demo is not False
        or result.network_status not in failures
        or type(result.numbers) is not list
        or type(result.discovered_count) is not int
        or result.discovered_count != len(result.numbers)
        or type(result.access_failures) is not list
        or len(result.access_failures) > 1
    ):
        raise ValueError("invalid interrupted discovery result")
    pattern = r"[0-9]{19}" if namespace == "44fz" else r"[0-9]{11}"
    members = []
    for item in result.numbers:
        if (
            type(item) is not DiscoveredRegistryNumber
            or item.source != source
            or item.source_type != source
            or item.law_type != namespace
            or item.is_demo is not False
            or type(item.registry_number) is not str
            or re.fullmatch(pattern, item.registry_number) is None
        ):
            raise ValueError("invalid pending discovery identity")
        members.append(item.registry_number)
    if len(set(members)) != len(members):
        raise ValueError("duplicate pending discovery identity")
    observation = result.access_failures[0] if result.access_failures else None
    if result.access_failures and type(observation) is not dict:
        raise ValueError("invalid discovery failure observation")
    return result.network_status, sorted(members), observation
