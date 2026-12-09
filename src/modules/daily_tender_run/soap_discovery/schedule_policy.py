"""Pure bounded queue planner, not a launchd/cron service."""

import re
from datetime import timedelta
from zoneinfo import ZoneInfo

from src.modules.daily_tender_run.soap_discovery.soap_catalog import (
    MAX_SLICES,
    SliceKey,
)


def plan(*, now, regions, lookback, states, governor, budget, include_events=False):
    if type(include_events) is not bool:
        raise ValueError("event_scope")
    if (
        now.utcoffset() is None
        or type(lookback) is not int
        or not 1 <= lookback <= 7
        or not regions
        or len(regions) > 8
        or len(set(regions)) != len(regions)
        or any(type(r) is not str or not re.fullmatch(r"[0-9]{2}", r) for r in regions)
        or type(budget) is not int
        or not 0 <= budget <= MAX_SLICES
    ):
        raise ValueError("scope")
    if governor not in ("normal", "reduced", "hold"):
        raise ValueError("governor")
    allowed = {"VERIFIED_SLICE", "MISSING", "INCOMPLETE", "STALE", "INVALID", "REVIEW"}
    if any(v not in allowed for v in states.values()):
        raise ValueError("state")
    limit = min(budget, {"normal": 2, "reduced": 1, "hold": 0}[governor])
    today = now.astimezone(ZoneInfo("Europe/Moscow")).date()
    keys = tuple(
        SliceKey(sub, region, today - timedelta(days=offset), typ)
        for offset in range(1, lookback + 1)
        for region in regions
        for sub, typ in (
            ("PRIZ", "epNotificationEF2020"),
            ("RI223", "purchaseNotice"),
            ("PRIZ", "epNotificationEZK2020"),
            ("PRIZ", "epNotificationEOK2020"),
        )
        + (
            (("PRIZ", "epNotificationCancel"), ("PRIZ", "epNoticeApplicationCancel"))
            if include_events
            else ()
        )
    )
    # Most recent closed day first. No stale/ambiguous refresh without review.
    todo = tuple(k for k in keys if states.get(k, "MISSING") == "MISSING")[:limit]
    review = tuple(
        k for k in keys if states.get(k, "MISSING") not in ("MISSING", "VERIFIED_SLICE")
    )
    return todo, review
