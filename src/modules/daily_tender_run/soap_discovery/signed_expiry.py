"""Conservative local expiry metadata; no network or secrets in diagnostics."""

import base64
import json
from datetime import UTC, datetime, timedelta
from urllib.parse import parse_qsl, urlsplit

from src.modules.daily_tender_run.soap_discovery.resumable import CollectionHold


def need(v, reason):
    if not v:
        raise CollectionHold(reason)


def timestamp(value):
    try:
        n = int(value)
        if 946684800 <= n <= 4102444800:
            return datetime.fromtimestamp(n, UTC)
        if 946684800000 <= n <= 4102444800000:
            return datetime.fromtimestamp(n / 1000, UTC)
    except (ValueError, TypeError, OverflowError):
        pass
    try:
        t = datetime.fromisoformat(value)
        return t.astimezone(UTC) if t.utcoffset() is not None else None
    except (ValueError, TypeError, AttributeError):
        return None


def declared_expiries(url):
    """Return only possible time metadata; never URL, query or token text."""
    pairs = [
        (k.lower(), v)
        for k, v in parse_qsl(urlsplit(url).query, keep_blank_values=True)
    ]
    query = dict(pairs)
    names = {
        "x-amz-date",
        "x-amz-expires",
        "x-goog-date",
        "x-goog-expires",
        "expires",
        "expiry",
        "expiration",
        "expire",
        "exp",
        "se",
    }
    for name in names:
        need(sum(k == name for k, _ in pairs) <= 1, "archive_expiry_ambiguous")
    found = []
    for prefix in ("x-amz", "x-goog"):
        if prefix + "-date" in query and prefix + "-expires" in query:
            try:
                start = datetime.strptime(
                    query[prefix + "-date"], "%Y%m%dT%H%M%SZ"
                ).replace(tzinfo=UTC)
                sec = int(query[prefix + "-expires"])
                need(0 <= sec <= 604800, "archive_expiry_ambiguous")
                found.append(start + timedelta(seconds=sec))
            except (ValueError, OverflowError):
                raise CollectionHold("archive_expiry_ambiguous") from None
        elif prefix + "-date" in query or prefix + "-expires" in query:
            raise CollectionHold("archive_expiry_ambiguous")
    for k in ("expires", "expiry", "expiration", "expire", "exp", "se"):
        if k in query:
            t = timestamp(query[k])
            need(t is not None, "archive_expiry_ambiguous")
            found.append(t)
    for val in query.values():
        if val.count(".") == 2 and len(val) <= 32768:
            try:
                raw = val.split(".")[1]
                value = json.loads(
                    base64.urlsafe_b64decode(raw + "=" * (-len(raw) % 4))
                )
                if type(value) is dict and type(value.get("exp")) is int:
                    t = timestamp(str(value["exp"]))
                    if t is not None:
                        found.append(t)
            except (ValueError, UnicodeError, TypeError):
                pass
    return found
