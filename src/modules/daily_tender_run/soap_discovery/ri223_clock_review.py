"""Separate RI223 time-review metadata from a caller-verified Notice.

No default timezone, source requests, eligibility, expiry, or integration with
the existing strict active shortlist schema. Caller must verify source receipts.
"""

import re
from datetime import UTC, datetime, timedelta

SCHEMA = "tender.dtr-ri223-clock-review/1"
CLOCK = re.compile(
    r"[0-9]{4}-[0-9]{2}-[0-9]{2}T[0-9]{2}:[0-9]{2}:[0-9]{2}"
    r"(?:\.[0-9]{1,6})?(?P<zone>Z|[+-][0-9]{2}:[0-9]{2})?"
)


def _field(raw, parsed):
    result = {
        "state": "SOURCE_INVALID_OR_CONTRADICTORY",
        "source_as_published": None,
        "utc": None,
    }
    if raw is None and parsed is None:
        return result | {"state": "SOURCE_ABSENT"}
    if type(raw) is not str or not (match := CLOCK.fullmatch(raw)):
        return result
    try:
        value = datetime.fromisoformat(raw)
        zone = match["zone"]
        if zone is None:
            if value.utcoffset() is None and parsed is None:
                return result | {
                    "state": "SOURCE_WALL_CLOCK_UNCONFIRMED",
                    "source_as_published": raw,
                }
            return result
        if zone != "Z":
            hours, minutes = int(zone[1:3]), int(zone[4:6])
            if minutes > 59 or hours > 14 or (hours == 14 and minutes):
                return result
        offset = value.utcoffset()
        if offset is None or abs(offset) > timedelta(hours=14):
            return result
        utc_value = value.astimezone(UTC)
        if (
            type(parsed) is datetime
            and parsed.utcoffset() is not None
            and parsed.astimezone(UTC) == utc_value
        ):
            return {
                "state": "EXPLICIT_SOURCE_OFFSET",
                "source_as_published": raw,
                "utc": utc_value.isoformat(),
            }
    except (ValueError, TypeError, OverflowError):
        pass
    return result


def metadata_for_notice(notice):
    """Return separate source-bound review metadata, or None if not needed.

    The binding joins only the exact law/registry/revision/XML digest.
    This function deliberately cannot decide present legal status/client
    eligibility or provide automatic time-based expiry. No region or buyer
    clock is read. No change to a existing shortlist/1 row.
    """
    if notice.law != "223fz":
        return None
    if (
        notice.document_type != "purchaseNotice"
        or type(notice.registry) is not str
        or re.fullmatch(r"[0-9]{11}", notice.registry) is None
        or type(notice.version) is not int
        or not 1 <= notice.version <= 999999
        or type(notice.xml_sha256) is not str
        or re.fullmatch(r"[0-9a-f]{64}", notice.xml_sha256) is None
    ):
        raise ValueError("RI223 notice identity")
    publication = _field(notice.published_raw, notice.published_utc)
    deadline = _field(notice.deadline_raw, notice.deadline_utc)
    if publication["state"] == deadline["state"] == "EXPLICIT_SOURCE_OFFSET":
        return None
    return {
        "schema": SCHEMA,
        "law": "223fz",
        "registry_number": notice.registry,
        "revision": notice.version,
        "notice_sha256": notice.xml_sha256,
        "publication": publication,
        "deadline": deadline,
        "state": "NEEDS_TIMEZONE_REVIEW",
        "customer_or_region_timezone_inferred": False,
        "automatic_expiry_allowed": False,
        "live_status_verified": False,
        "eligibility_verified": False,
    }
