"""Finite regional census. No source calls, updates, or market-completeness claims."""

import math
from collections import Counter
from datetime import UTC, date, datetime
from itertools import groupby

from src.modules.daily_tender_run.soap_discovery.backlog import TYPES, PilotPlan
from src.modules.daily_tender_run.soap_discovery.queue_runner import closed_day
from src.modules.daily_tender_run.soap_discovery.resumable import ident
from src.modules.daily_tender_run.soap_discovery.soap_catalog import SliceKey

STATES = {"MISSING", "NOT_DUE", "PENDING", "READY", "REVIEW", "VERIFIED"}
PROFILES = {"44fz": "arvectum-it", "223fz": "arvectum-it-223"}


def capacity_floor(regions_by_law, *, tick_ceiling):
    """One listing/cell lower bound before any archives, retries or review."""
    if (
        set(regions_by_law) != set(PROFILES)
        or any(type(n) is not int or not 0 <= n <= 100 for n in regions_by_law.values())
        or type(tick_ceiling) is not int
        or not 1 <= tick_ceiling <= 86400
    ):
        raise ValueError("capacity_bounds")
    by_law = {
        law: count * (3 if law == "44fz" else 1)
        for law, count in regions_by_law.items()
    }

    return _capacity(by_law, tick_ceiling)


def _capacity(by_law, tick_ceiling):
    cells = sum(by_law.values())
    return {
        "new_listing_cells_per_closed_day": cells,
        "by_law": by_law,
        "admitted_tick_ceiling_per_day": tick_ceiling,
        "minimum_ticks_shortfall_per_day": max(0, cells - tick_ceiling),
        "minimum_days_for_one_closed_day_of_listings": math.ceil(cells / tick_ceiling),
        "archive_get_backoff_and_review_excluded": True,
    }


def _observed(row):
    status = row["status"]
    if status not in STATES:
        raise ValueError("cell_state")
    if status == "VERIFIED" and any(
        row.get(key, 0)
        for key in (
            "pending",
            "review",
            "rejected_members",
            "expired_links",
            "retry_waiting",
            "retry_ready",
            "partial_archives",
            "generation_count",
        )
    ):
        raise ValueError("verified_cell_conflict")
    if row.get("retry_reasons") == {"DOWNLOAD_TIMEOUT": 1} and status == "PENDING":
        return "PENDING_TIMEOUT_REVIEW"
    return status


def project(*, plan, approved_tail, history, cells, now, observed_at, tick_ceiling):
    """Distinguish admitted old receipts, installed and unrolled closed cells."""
    if (
        type(plan) is not PilotPlan
        or type(approved_tail) is not date
        or not plan.first_day <= plan.last_day <= approved_tail
        or not 0 <= (approved_tail - plan.first_day).days <= 92
        or now.utcoffset() is None
        or observed_at.utcoffset() is None
        or observed_at > now
        or type(tick_ceiling) is not int
        or not 1 <= tick_ceiling <= 86400
        or not plan.regions
        or len(set(plan.regions)) != len(plan.regions)
    ):
        raise ValueError("scope_or_clock")
    if not isinstance(history, tuple) or any(
        type(k) is not SliceKey
        or k.day >= plan.first_day
        or k.region not in plan.regions
        or (k.subsystem, k.document_type) not in TYPES
        for k in history
    ):
        raise ValueError("history_scope")
    closed_now, closed_at_report = closed_day(now), closed_day(observed_at)
    extended = PilotPlan(
        plan.sha256, plan.first_day, approved_tail, plan.regions, plan.document_types
    )
    all_keys = (*history, *extended.keys())
    expected = {ident(k): k for k in all_keys}
    installed = {ident(k): k for k in (*history, *plan.keys())}
    if len(expected) != len(all_keys):
        raise ValueError("duplicate_scope")
    observed = {}
    for c in cells:
        name = c["slice"]
        if name in observed or name not in installed:
            raise ValueError("unexpected_report_cell")
        if installed[name].day > closed_at_report and c["status"] != "NOT_DUE":
            raise ValueError("future_cell_evidence")
        observed[name] = _observed(c)
    entries = []
    for name, k in expected.items():
        if k.day > closed_now:
            state = "NOT_DUE"
        elif name not in installed:
            state = "APPROVED_NOT_ROLLED"
        elif name not in observed or observed[name] == "NOT_DUE":
            state = "NO_CLOSED_OBSERVATION"
        else:
            state = observed[name]
        entries.append(
            {
                "slice": name,
                "day": k.day.isoformat(),
                "law": k.law,
                "region": k.region,
                "document_type": k.document_type,
                "historical_admitted": k.day < plan.first_day,
                "state": state,
            }
        )

    def groups(keys):
        def group_key(row):
            return tuple(row[field] for field in keys)

        out = []
        for identity, value in groupby(sorted(entries, key=group_key), key=group_key):
            part = list(value)
            counts = Counter(row["state"] for row in part)
            out.append(
                {
                    **dict(zip(keys, identity)),
                    "configured": len(part),
                    "closed": len(part) - counts["NOT_DUE"],
                    "verified": counts["VERIFIED"],
                    "states": dict(sorted(counts.items())),
                    "oldest_unverified_closed": min(
                        (
                            r["day"]
                            for r in part
                            if r["state"] not in ("NOT_DUE", "VERIFIED")
                        ),
                        default=None,
                    ),
                }
            )
        return out

    return {
        "schema": "tender.dtr-regional-coverage-recovery/1",
        "as_of_utc": now.astimezone(UTC).isoformat(),
        "observation_utc": observed_at.astimezone(UTC).isoformat(),
        "observation_age_seconds": int((now - observed_at).total_seconds()),
        "closed_through_utc_and_msk": closed_now.isoformat(),
        "approved_plan_tail": approved_tail.isoformat(),
        "installed_plan_tail": plan.last_day.isoformat(),
        "same_day_coverage_verified": False,
        "nationwide_region_roster_verified": False,
        "current_market_complete": False,
        "approved_live_scope_expansion": False,
        "capacity": _capacity(
            {
                law: len(
                    {
                        (r["region"], r["document_type"])
                        for r in entries
                        if r["law"] == law and not r["historical_admitted"]
                    }
                )
                for law in PROFILES
            },
            tick_ceiling,
        ),
        "profiles": [
            dict(profile_id=PROFILES[r["law"]], **r) for r in groups(("law",))
        ],
        "by_region_type_day": groups(("law", "region", "document_type", "day")),
    }


def parse_utc(value):
    stamp = datetime.fromisoformat(value)
    if stamp.utcoffset() is None or stamp.astimezone(UTC).isoformat() != value:
        raise ValueError("noncanonical_utc")
    return stamp
